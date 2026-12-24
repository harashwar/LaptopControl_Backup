"""Tests for Phase 5 Antigravity Integration, Project Manager, Task Queue, and WebSocket."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from agent.antigravity.antigravity_adapter import AntigravityAdapter
from agent.antigravity.antigravity_controller import AntigravityAutomationError
from agent.antigravity.antigravity_detector import AntigravityDetectionResult
from agent.antigravity.antigravity_status import TaskAssessment
from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app
from agent.terminal.terminal_security import TerminalSecurityError


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _make_runtime(tmp_path: Path) -> AgentRuntime:
    return AgentRuntime.create(AgentConfig(db_path=tmp_path / "phase5_test.db"))


def _seed_device_and_session(runtime: AgentRuntime) -> tuple[str, str, Ed25519PrivateKey]:
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Redmi-Phase5",
        device_model="23076RN4BI",
        public_key=pub_b64,
        key_fingerprint="fp-p5-1",
        credential_ref="cred-p5-1",
    )
    sess = runtime.session_repo.create(device_id=dev.id, remote_ip="192.168.1.70")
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


class _FakeAdapter(AntigravityAdapter):
    def __init__(self, *, fail_submit: bool = False, running: bool = True) -> None:
        super().__init__()
        self.fail_submit = fail_submit
        self.running = running
        self.launched_paths: list[Path | None] = []
        self.submitted_prompts: list[str] = []

    def get_detection(self) -> AntigravityDetectionResult:
        return AntigravityDetectionResult(
            installed=True,
            running=self.running,
            executable_path=r"C:\Fake\Antigravity IDE.exe",
            window_title="app_control (Workspace) - Antigravity" if self.running else None,
            active_workspace="app_control" if self.running else None,
            window_handle=12345 if self.running else None,
        )

    def launch(self, project_path: Path | None = None) -> AntigravityDetectionResult:
        self.launched_paths.append(project_path)
        self.running = True
        return self.get_detection()

    def submit_prompt(self, prompt_text: str) -> TaskAssessment:
        if self.fail_submit:
            raise AntigravityAutomationError("Antigravity window lost focus")
        self.submitted_prompts.append(prompt_text)
        return TaskAssessment(
            status="running",
            confidence=0.6,
            summary="Submitted to visible Antigravity IDE",
        )


def test_project_registration_and_path_validation(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    proj_dir = tmp_path / "my_project"
    proj_dir.mkdir()

    proj = runtime.antigravity_manager.register_project(str(proj_dir), name="MyProject")
    assert proj.name == "MyProject"
    assert len(runtime.antigravity_manager.list_projects()) == 1

    with pytest.raises(TerminalSecurityError):
        runtime.antigravity_manager.register_project(str(proj_dir / ".." / "missing"))


def test_antigravity_sequential_queue_approval_needs_attention_and_revocation(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    fake_adapter = _FakeAdapter()
    runtime.antigravity_manager._adapter = fake_adapter

    proj_dir = tmp_path / "demo_proj"
    proj_dir.mkdir()
    proj = runtime.antigravity_manager.register_project(str(proj_dir), name="DemoProj")
    device_id, session_id, priv = _seed_device_and_session(runtime)

    with TestClient(create_app(runtime)) as client:
        # Unauthenticated rejected
        assert client.get("/api/v1/antigravity/status").status_code == 401

        # Status & Launch
        st = client.get(
            "/api/v1/antigravity/status",
            headers=_signed_headers("GET", "/api/v1/antigravity/status", device_id, session_id, priv),
        )
        assert st.status_code == 200
        assert st.json()["status"]["installed"] is True

        op = client.post(
            f"/api/v1/antigravity/projects/{proj.id}/open",
            headers=_signed_headers("POST", f"/api/v1/antigravity/projects/{proj.id}/open", device_id, session_id, priv),
        )
        assert op.status_code == 200
        assert len(fake_adapter.launched_paths) == 1

        # Submit Task 1 (waiting_for_approval) + idempotency
        t1_body = {"project_id": proj.id, "prompt": "Add unit tests", "client_request_id": "ag-1"}
        r1 = client.post("/api/v1/antigravity/tasks", json=t1_body, headers=_signed_headers("POST", "/api/v1/antigravity/tasks", device_id, session_id, priv))
        r1_dup = client.post("/api/v1/antigravity/tasks", json=t1_body, headers=_signed_headers("POST", "/api/v1/antigravity/tasks", device_id, session_id, priv))
        assert r1.status_code == 200
        assert r1.json()["task"]["status"] == "waiting_for_approval"
        assert r1.json()["task"]["task_id"] == r1_dup.json()["task"]["task_id"]
        t1_id = r1.json()["task"]["task_id"]

        # Submit Task 2 while Task 1 is active -> stays 'queued'
        t2_body = {"project_id": proj.id, "prompt": "Update README", "client_request_id": "ag-2"}
        r2 = client.post("/api/v1/antigravity/tasks", json=t2_body, headers=_signed_headers("POST", "/api/v1/antigravity/tasks", device_id, session_id, priv))
        assert r2.status_code == 200
        assert r2.json()["task"]["status"] == "queued"
        t2_id = r2.json()["task"]["task_id"]

        # Pause/Resume & Reorder
        p_resp = client.post("/api/v1/antigravity/queue/pause", headers=_signed_headers("POST", "/api/v1/antigravity/queue/pause", device_id, session_id, priv))
        assert p_resp.json()["queue"]["state"] == "paused"
        res_resp = client.post("/api/v1/antigravity/queue/resume", headers=_signed_headers("POST", "/api/v1/antigravity/queue/resume", device_id, session_id, priv))
        assert res_resp.json()["queue"]["state"] == "running"

        # Approve Task 1 -> submits visibly -> status becomes 'running'
        runtime.antigravity_manager.run_threadsafe(runtime.antigravity_manager.approve_task(t1_id)).result(timeout=5)
        assert runtime.antigravity_manager.get_task(t1_id).status == "running"
        assert fake_adapter.submitted_prompts == ["Add unit tests"]
        # Task 2 must STILL be queued while Task 1 is running
        assert runtime.antigravity_manager.get_task(t2_id).status == "queued"

        # Complete Task 1 -> Task 2 advances to 'waiting_for_approval'
        runtime.antigravity_manager.run_threadsafe(runtime.antigravity_manager.mark_task_completed(t1_id)).result(timeout=5)
        assert runtime.antigravity_manager.get_task(t1_id).status == "completed"
        assert runtime.antigravity_manager.get_task(t2_id).status == "waiting_for_approval"

        # Uncertain submission failure -> 'needs_attention' and pauses queue
        fake_adapter.fail_submit = True
        runtime.antigravity_manager.run_threadsafe(runtime.antigravity_manager.approve_task(t2_id)).result(timeout=5)
        assert runtime.antigravity_manager.get_task(t2_id).status == "needs_attention"
        assert runtime.antigravity_manager.get_queue().state == "paused"

        # Revoked device rejected
        runtime.pairing_service.revoke_device(device_id)
        rev = client.get(
            "/api/v1/antigravity/status",
            headers=_signed_headers("GET", "/api/v1/antigravity/status", device_id, session_id, priv),
        )
        assert rev.status_code in (401, 403)


def test_antigravity_restart_recovery_marks_running_as_needs_attention(tmp_path: Path) -> None:
    db_path = tmp_path / "restart.db"
    rt1 = AgentRuntime.create(AgentConfig(db_path=db_path))
    proj_dir = tmp_path / "p"
    proj_dir.mkdir()
    proj = rt1.antigravity_manager.register_project(str(proj_dir))
    dev_id, _, _ = _seed_device_and_session(rt1)
    task = rt1.antigravity_manager.submit_task(
        device_id=dev_id,
        project_id=proj.id,
        prompt_text="Long task",
        client_request_id="req-restart",
    )
    rt1.db._conn.execute("UPDATE antigravity_tasks SET status = 'running' WHERE id = ?", (task.task_id,))
    rt1.db._conn.commit()
    rt1.db.close()

    # Restart runtime -> recovers stale 'running' task as 'needs_attention' & pauses queue
    rt2 = AgentRuntime.create(AgentConfig(db_path=db_path))
    recovered = rt2.antigravity_manager.get_task(task.task_id)
    assert recovered.status == "needs_attention"
    assert rt2.antigravity_manager.get_queue().state == "paused"
