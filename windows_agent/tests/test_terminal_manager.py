"""Tests for Phase 4 Terminal Manager, directory security, command execution, and WebSocket."""

from __future__ import annotations

import asyncio
import base64
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app
from agent.terminal.terminal_security import (
    TerminalSecurityError,
    parse_and_validate_command,
    validate_working_directory,
)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _make_runtime(tmp_path: Path) -> AgentRuntime:
    return AgentRuntime.create(AgentConfig(db_path=tmp_path / "phase4_test.db"))


def _seed_device_and_session(runtime: AgentRuntime) -> tuple[str, str, Ed25519PrivateKey]:
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Redmi-Phase4",
        device_model="23076RN4BI",
        public_key=pub_b64,
        key_fingerprint="fp-p4-1",
        credential_ref="cred-p4-1",
    )
    sess = runtime.session_repo.create(device_id=dev.id, remote_ip="192.168.1.60")
    return dev.id, sess.id, priv


def _signed_headers(
    method: str,
    path: str,
    device_id: str,
    session_id: str,
    priv: Ed25519PrivateKey,
) -> dict[str, str]:
    ts = datetime.now(timezone.utc).isoformat()
    msg = f"{method}|{path}|{ts}|{session_id}".encode("utf-8")
    return {
        "X-Device-Id": device_id,
        "X-Session-Id": session_id,
        "X-Timestamp": ts,
        "X-Signature": _b64(priv.sign(msg)),
    }


def test_working_directory_traversal_and_symlink_escape_rejected(tmp_path: Path) -> None:
    approved = tmp_path / "approved"
    outside = tmp_path / "outside"
    approved.mkdir()
    outside.mkdir()

    # Valid directory passes
    resolved = validate_working_directory(str(approved), [str(approved)])
    assert resolved == Path(os.path.realpath(approved))

    # Outside directory rejected
    with pytest.raises(TerminalSecurityError):
        validate_working_directory(str(outside), [str(approved)])

    # Traversal rejected
    with pytest.raises(TerminalSecurityError):
        validate_working_directory(str(approved / ".." / "outside"), [str(approved)])

    # Symlink escape rejected (when OS allows symlink creation)
    escape_link = approved / "escape_link"
    try:
        os.symlink(outside, escape_link, target_is_directory=True)
    except OSError:
        pass
    else:
        with pytest.raises(TerminalSecurityError):
            validate_working_directory(str(escape_link), [str(approved)])


def test_command_parser_blocks_metachars_and_flags_high_risk() -> None:
    # Null bytes are always rejected
    with pytest.raises(TerminalSecurityError):
        parse_and_validate_command("echo hi\x00world")

    # Multiline PowerShell & pipes are allowed (session approval gates execution)
    multiline = parse_and_validate_command("$x = 1\nWrite-Output $x | Out-String")
    assert multiline.is_high_risk is False
    assert "\n" in multiline.raw_command

    # rm is allowed without OS-critical high-risk flag (delete backup + audit log protect files)
    rm_cmd = parse_and_validate_command("rm temp.txt")
    assert rm_cmd.is_high_risk is False

    # OS-critical commands remain high-risk
    risky = parse_and_validate_command("shutdown /r /t 0")
    assert risky.is_high_risk is True
    assert risky.risk_reason is not None


def test_delete_backup_and_extraction(tmp_path: Path) -> None:
    from agent.terminal.terminal_security import backup_delete_targets, extract_delete_targets

    target_file = tmp_path / "important.txt"
    target_file.write_text("preserve me", encoding="utf-8")
    targets = extract_delete_targets("rm important.txt", tmp_path)
    assert targets == [target_file]

    backed_up = backup_delete_targets(targets, "cmd-test-12345678")
    assert len(backed_up) == 1
    orig, bak = backed_up[0]
    assert orig == str(target_file)
    assert Path(bak).read_text(encoding="utf-8") == "preserve me"


def test_terminal_rest_auth_session_approval_execution_and_rejection(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    work_dir = tmp_path / "workspace"
    work_dir.mkdir()
    approved_dir = runtime.terminal_manager.add_approved_directory(str(work_dir), label="Workspace")

    device_id, session_id, priv = _seed_device_and_session(runtime)
    with TestClient(create_app(runtime)) as client:
        # Unauthenticated request rejected
        assert client.get("/api/v1/terminal/directories").status_code == 401

        # List approved directories
        dirs_resp = client.get(
            "/api/v1/terminal/directories",
            headers=_signed_headers("GET", "/api/v1/terminal/directories", device_id, session_id, priv),
        )
        assert dirs_resp.status_code == 200
        assert dirs_resp.json()["directories"][0]["id"] == approved_dir.id

        # Unapproved directory rejected
        bad_sess = client.post(
            "/api/v1/terminal/sessions",
            json={"directory_id": "nonexistent-dir"},
            headers=_signed_headers("POST", "/api/v1/terminal/sessions", device_id, session_id, priv),
        )
        assert bad_sess.status_code == 403

        # Create terminal session
        sess_resp = client.post(
            "/api/v1/terminal/sessions",
            json={"directory_id": approved_dir.id},
            headers=_signed_headers("POST", "/api/v1/terminal/sessions", device_id, session_id, priv),
        )
        assert sess_resp.status_code == 200
        term_sid = sess_resp.json()["session"]["session_id"]

        # Rejection flow (only shutdown/restart commands require approval)
        cmd_path = f"/api/v1/terminal/sessions/{term_sid}/commands"
        rej_sub = client.post(
            cmd_path,
            json={"command": "shutdown /r /t 60", "client_request_id": "req-rej"},
            headers=_signed_headers("POST", cmd_path, device_id, session_id, priv),
        )
        assert rej_sub.json()["command"]["is_high_risk"] is True
        rej_id = rej_sub.json()["command"]["command_id"]
        runtime.terminal_manager.run_threadsafe(runtime.terminal_manager.reject_command(rej_id)).result(timeout=5)
        assert runtime.terminal_manager.get_command(rej_id).status == "rejected"

        # Normal command auto-execution + WebSocket live output + exit code
        with client.websocket_connect("/ws/v1/terminal") as ws:
            ts = datetime.now(timezone.utc).isoformat()
            auth_msg = f"WS|/ws/v1/terminal|{ts}|{session_id}".encode("utf-8")
            ws.send_json(
                {
                    "type": "terminal.auth",
                    "version": "1.0.0",
                    "device_id": device_id,
                    "session_id": session_id,
                    "timestamp": ts,
                    "signature": _b64(priv.sign(auth_msg)),
                }
            )
            assert ws.receive_json()["type"] == "terminal.ready"

            # Submit normal command over REST (auto-approves & runs without dialog)
            script_file = work_dir / "hello.py"
            script_file.write_text("import sys\nprint('hello_out')\nprint('hello_err', file=sys.stderr)\n", encoding="utf-8")
            payload = {
                "command": f'& "{sys.executable}" hello.py',
                "client_request_id": "req-1",
                "timeout_seconds": 30,
            }
            sub1 = client.post(cmd_path, json=payload, headers=_signed_headers("POST", cmd_path, device_id, session_id, priv))
            sub2 = client.post(cmd_path, json=payload, headers=_signed_headers("POST", cmd_path, device_id, session_id, priv))
            assert sub1.status_code == 200
            assert sub1.json()["command"]["command_id"] == sub2.json()["command"]["command_id"]
            seen_statuses = []
            outputs = []
            for _ in range(20):
                evt = ws.receive_json()
                if evt["type"] == "terminal.output":
                    outputs.append((evt["channel"], evt["chunk"]))
                elif evt["type"] == "terminal.command_status":
                    seen_statuses.append(evt["command"]["status"])
                    if evt["command"]["status"] in ("completed", "failed", "stopped", "timeout"):
                        assert evt["command"]["exit_code"] == 0
                        break

            assert "completed" in seen_statuses
            combined_out = "".join(c for ch, c in outputs if ch == "stdout")
            combined_err = "".join(c for ch, c in outputs if ch == "stderr")
            assert "hello_out" in combined_out
            assert "hello_err" in combined_err

    # Verify audit events recorded in terminal_events
    ev_rows = runtime.db._conn.execute("SELECT event_type FROM terminal_events").fetchall()
    ev_types = {r["event_type"] for r in ev_rows}
    assert "terminal.command_requested" in ev_types
    assert "terminal.command_approved" in ev_types
    assert "terminal.command_rejected" in ev_types
    assert "terminal.command_completed" in ev_types


def test_terminal_command_cancellation_timeout_and_revocation(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    work_dir = tmp_path / "workspace2"
    work_dir.mkdir()
    approved_dir = runtime.terminal_manager.add_approved_directory(str(work_dir))
    device_id, session_id, priv = _seed_device_and_session(runtime)
    client = TestClient(create_app(runtime))

    sess_resp = client.post(
        "/api/v1/terminal/sessions",
        json={"directory_id": approved_dir.id},
        headers=_signed_headers("POST", "/api/v1/terminal/sessions", device_id, session_id, priv),
    )
    term_sid = sess_resp.json()["session"]["session_id"]

    # Long-running command cancelled via /stop
    sleep_file = work_dir / "sleepy.py"
    sleep_file.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    cmd_path = f"/api/v1/terminal/sessions/{term_sid}/commands"
    sub = client.post(
        cmd_path,
        json={"command": f'"{sys.executable}" sleepy.py', "client_request_id": "req-stop"},
        headers=_signed_headers("POST", cmd_path, device_id, session_id, priv),
    )
    cmd_id = sub.json()["command"]["command_id"]

    async def _run_and_stop() -> str:
        await runtime.terminal_manager.approve_command(cmd_id)
        await asyncio.sleep(0.2)
        stopped = await runtime.terminal_manager.stop_command(cmd_id, device_id=device_id)
        return stopped.status

    assert asyncio.run(_run_and_stop()) == "stopped"

    # Device revocation blocks further terminal requests
    runtime.pairing_service.revoke_device(device_id)
    revoked_resp = client.get(
        "/api/v1/terminal/directories",
        headers=_signed_headers("GET", "/api/v1/terminal/directories", device_id, session_id, priv),
    )
    assert revoked_resp.status_code in (401, 403)


def test_inactive_terminal_session_auto_closed(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    work_dir = tmp_path / "workspace_idle"
    work_dir.mkdir()
    approved_dir = runtime.terminal_manager.add_approved_directory(str(work_dir))
    device_id, _, _ = _seed_device_and_session(runtime)
    sess = runtime.terminal_manager.create_session(
        device_id=device_id,
        directory_id=approved_dir.id,
    )
    # Backdate last_activity_at by 10 minutes
    runtime.db._conn.execute(
        "UPDATE terminal_sessions SET last_activity_at = '2020-01-01T00:00:00+00:00' WHERE id = ?",
        (sess.session_id,),
    )
    runtime.db._conn.commit()
    closed = runtime.terminal_manager.cleanup_inactive_sessions(timeout_seconds=300)
    assert any(s.session_id == sess.session_id and s.status == "closed" for s in closed)
    assert runtime.terminal_manager.get_session(sess.session_id).status == "closed"
