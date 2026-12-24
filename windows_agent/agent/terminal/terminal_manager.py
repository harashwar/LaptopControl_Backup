"""Terminal Manager: directory allowlist, session lifecycle, command approval, execution, and WS streaming."""

from __future__ import annotations

import asyncio
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import WebSocket, WebSocketDisconnect

from agent.database.repositories import DeviceRepository, SessionRepository
from agent.logging_setup import get_logger
from agent.security.crypto import verify_ed25519_signature
from agent.terminal.command_executor import CommandExecutor
from agent.terminal.terminal_models import (
    TerminalCommandOut,
    TerminalDirectoryOut,
    TerminalSessionOut,
    TerminalWsAuthMessage,
)
from agent.terminal.terminal_security import (
    TerminalSecurityError,
    backup_delete_targets,
    canonicalize_approved_directory,
    extract_delete_targets,
    parse_and_validate_command,
    validate_working_directory,
)
from agent.terminal.terminal_session import ActiveCommandRuntime

logger = get_logger("terminal.manager")

MAX_SESSIONS_PER_DEVICE = 5
MAX_CONCURRENT_COMMANDS = 3
INACTIVE_SESSION_TIMEOUT_SECONDS = 300  # 5 minutes


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TerminalManager:
    """Supervises approved working directories, terminal sessions, command approvals, and live output."""

    def __init__(
        self,
        *,
        conn: sqlite3.Connection,
        device_repo: DeviceRepository,
        session_repo: SessionRepository,
        executor: Optional[CommandExecutor] = None,
    ) -> None:
        self._conn = conn
        self._device_repo = device_repo
        self._session_repo = session_repo
        self._executor = executor or CommandExecutor()
        self._running_commands: dict[str, ActiveCommandRuntime] = {}
        self._command_buffers: dict[str, ActiveCommandRuntime] = {}
        self._ws_subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._approved_sessions: set[str] = set()
        self._event_loop: Optional[asyncio.AbstractEventLoop] = None
        self._recover_stale_state()

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._event_loop = loop

    def run_threadsafe(self, coro: Any) -> Any:
        if self._event_loop is not None and self._event_loop.is_running():
            return asyncio.run_coroutine_threadsafe(coro, self._event_loop)
        return asyncio.run(coro)

    def _recover_stale_state(self) -> None:
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE terminal_commands
                SET status = 'stopped', finished_at = ?
                WHERE status IN ('pending_approval', 'approved', 'running')
                """,
                (now,),
            )
            self._conn.execute(
                """
                UPDATE terminal_sessions
                SET status = 'disconnected', running_command_id = NULL, closed_at = ?
                WHERE status = 'active'
                """,
                (now,),
            )

    def _log_event(
        self,
        *,
        event_type: str,
        success: bool,
        device_id: str | None = None,
        session_id: str | None = None,
        command_id: str | None = None,
        detail: str | None = None,
    ) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO terminal_events (session_id, command_id, device_id, event_type, success, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, command_id, device_id, event_type, 1 if success else 0, detail, _utc_now()),
            )

    # ------------------------------------------------------------------
    # Approved working directories (Windows-managed)
    # ------------------------------------------------------------------

    def add_approved_directory(self, raw_path: str, label: str | None = None) -> TerminalDirectoryOut:
        resolved = canonicalize_approved_directory(raw_path)
        dir_label = (label or resolved.name or str(resolved)).strip()
        now = _utc_now()
        existing = self._conn.execute(
            "SELECT id, created_at FROM terminal_directories WHERE path = ?",
            (str(resolved),),
        ).fetchone()
        if existing:
            dir_id = existing["id"]
            created_at = existing["created_at"]
            with self._conn:
                self._conn.execute(
                    """
                    UPDATE terminal_directories
                    SET label = ?, is_active = 1, updated_at = ?
                    WHERE id = ?
                    """,
                    (dir_label, now, dir_id),
                )
        else:
            dir_id = str(uuid.uuid4())
            created_at = now
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO terminal_directories (id, path, label, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, 1, ?, ?)
                    """,
                    (dir_id, str(resolved), dir_label, now, now),
                )
        self._log_event(event_type="terminal.directory_added", success=True, detail=f"id={dir_id}")
        return TerminalDirectoryOut(
            id=dir_id,
            path=str(resolved),
            label=dir_label,
            is_active=True,
            created_at=created_at,
        )

    def remove_approved_directory(self, directory_id: str) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE terminal_directories SET is_active = 0, updated_at = ? WHERE id = ?",
                (_utc_now(), directory_id),
            )
        self._log_event(event_type="terminal.directory_removed", success=True, detail=f"id={directory_id}")

    def list_approved_directories(self) -> list[TerminalDirectoryOut]:
        rows = self._conn.execute(
            """
            SELECT id, path, label, is_active, created_at
            FROM terminal_directories
            WHERE is_active = 1
            ORDER BY label COLLATE NOCASE ASC
            """
        ).fetchall()
        return [
            TerminalDirectoryOut(
                id=r["id"],
                path=r["path"],
                label=r["label"],
                is_active=bool(r["is_active"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def _approved_paths(self) -> list[str]:
        return [d.path for d in self.list_approved_directories()]

    # ------------------------------------------------------------------
    # Terminal sessions
    # ------------------------------------------------------------------

    def _row_to_session(self, r: sqlite3.Row) -> TerminalSessionOut:
        return TerminalSessionOut(
            session_id=r["id"],
            device_id=r["device_id"],
            directory_id=r["directory_id"],
            working_dir=r["working_dir"],
            status=r["status"],
            running_command_id=r["running_command_id"],
            created_at=r["created_at"],
            last_activity_at=r["last_activity_at"],
            closed_at=r["closed_at"],
        )

    def create_session(self, *, device_id: str, directory_id: str) -> TerminalSessionOut:
        dir_row = self._conn.execute(
            "SELECT id, path FROM terminal_directories WHERE id = ? AND is_active = 1",
            (directory_id,),
        ).fetchone()
        if dir_row is None:
            raise TerminalSecurityError("Selected directory is not approved")

        validated_dir = validate_working_directory(dir_row["path"], self._approved_paths())

        # Immediately close any previously idle active sessions for this device
        self.cleanup_inactive_sessions(timeout_seconds=0)

        active_count = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM terminal_sessions WHERE device_id = ? AND status = 'active'",
            (device_id,),
        ).fetchone()["cnt"]
        if active_count >= MAX_SESSIONS_PER_DEVICE:
            raise TerminalSecurityError(
                f"Maximum active terminal sessions ({MAX_SESSIONS_PER_DEVICE}) reached"
            )

        sid = str(uuid.uuid4())
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO terminal_sessions (
                    id, device_id, directory_id, working_dir, status, running_command_id, created_at, last_activity_at
                )
                VALUES (?, ?, ?, ?, 'active', NULL, ?, ?)
                """,
                (sid, device_id, dir_row["id"], str(validated_dir), now, now),
            )
        self._log_event(
            event_type="terminal.session_created",
            success=True,
            device_id=device_id,
            session_id=sid,
        )
        return self.get_session(sid, device_id=device_id)

    def cleanup_inactive_sessions(
        self,
        timeout_seconds: int = INACTIVE_SESSION_TIMEOUT_SECONDS,
    ) -> list[TerminalSessionOut]:
        """Auto-close active sessions with no running command that exceeded inactivity timeout."""
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        rows = self._conn.execute(
            """
            SELECT * FROM terminal_sessions
            WHERE status = 'active' AND running_command_id IS NULL
            """
        ).fetchall()
        closed: list[TerminalSessionOut] = []
        for r in rows:
            try:
                last_dt = datetime.fromisoformat(r["last_activity_at"].replace("Z", "+00:00"))
            except ValueError:
                continue
            if (now_dt - last_dt).total_seconds() < timeout_seconds:
                continue
            sid = r["id"]
            dev_id = r["device_id"]
            self._approved_sessions.discard(sid)
            with self._conn:
                self._conn.execute(
                    """
                    UPDATE terminal_sessions
                    SET status = 'closed', closed_at = ?, last_activity_at = ?
                    WHERE id = ?
                    """,
                    (now, now, sid),
                )
            self._log_event(
                event_type="terminal.session_auto_closed",
                success=True,
                device_id=dev_id,
                session_id=sid,
                detail=f"inactive>={timeout_seconds}s",
            )
            sess_out = self.get_session(sid)
            closed.append(sess_out)
            if self._event_loop is not None and self._event_loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    self._broadcast(
                        dev_id,
                        {"type": "terminal.session_status", "session": sess_out.model_dump()},
                    ),
                    self._event_loop,
                )
        return closed

    def list_sessions(self, *, device_id: Optional[str] = None) -> list[TerminalSessionOut]:
        self.cleanup_inactive_sessions()
        if device_id:
            rows = self._conn.execute(
                "SELECT * FROM terminal_sessions WHERE device_id = ? ORDER BY created_at DESC LIMIT 50",
                (device_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM terminal_sessions ORDER BY created_at DESC LIMIT 50"
            ).fetchall()
        return [self._row_to_session(r) for r in rows]

    def get_session(self, session_id: str, *, device_id: Optional[str] = None) -> TerminalSessionOut:
        row = self._conn.execute(
            "SELECT * FROM terminal_sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        if row is None:
            raise KeyError("Terminal session not found")
        if device_id is not None and row["device_id"] != device_id:
            raise PermissionError("Terminal session does not belong to this device")
        return self._row_to_session(row)

    async def close_session(self, session_id: str, *, device_id: Optional[str] = None) -> TerminalSessionOut:
        sess = self.get_session(session_id, device_id=device_id)
        self._approved_sessions.discard(session_id)
        if sess.running_command_id:
            await self.stop_command(sess.running_command_id, device_id=sess.device_id)
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE terminal_sessions
                SET status = 'closed', running_command_id = NULL, last_activity_at = ?, closed_at = ?
                WHERE id = ?
                """,
                (now, now, session_id),
            )
            self._conn.execute(
                """
                UPDATE terminal_commands
                SET status = 'stopped', finished_at = ?
                WHERE session_id = ? AND status = 'pending_approval'
                """,
                (now, session_id),
            )
        self._log_event(
            event_type="terminal.session_closed",
            success=True,
            device_id=sess.device_id,
            session_id=session_id,
        )
        updated = self.get_session(session_id)
        await self._broadcast(sess.device_id, {"type": "terminal.session_status", "session": updated.model_dump()})
        return updated

    # ------------------------------------------------------------------
    # Command submission, approval, rejection, execution, cancellation
    # ------------------------------------------------------------------

    def _row_to_command(self, r: sqlite3.Row) -> TerminalCommandOut:
        buf = self._command_buffers.get(r["id"])
        return TerminalCommandOut(
            command_id=r["id"],
            session_id=r["session_id"],
            client_request_id=r["client_request_id"],
            command_text=r["command_text"],
            working_dir=r["working_dir"],
            status=r["status"],
            is_high_risk=bool(r["is_high_risk"]),
            risk_reason=r["risk_reason"],
            exit_code=r["exit_code"],
            output_truncated=bool(r["output_truncated"]),
            stdout_preview=buf.stdout_text if buf else "",
            stderr_preview=buf.stderr_text if buf else "",
            created_at=r["created_at"],
            approved_at=r["approved_at"],
            started_at=r["started_at"],
            finished_at=r["finished_at"],
        )

    def submit_command(
        self,
        *,
        session_id: str,
        device_id: str,
        command_text: str,
        client_request_id: str,
        timeout_seconds: int = 60,
    ) -> TerminalCommandOut:
        sess = self.get_session(session_id, device_id=device_id)
        if sess.status != "active":
            raise TerminalSecurityError("Terminal session is not active")

        # Idempotency check
        existing = self._conn.execute(
            "SELECT * FROM terminal_commands WHERE device_id = ? AND client_request_id = ?",
            (device_id, client_request_id),
        ).fetchone()
        if existing is not None:
            return self._row_to_command(existing)

        if len(self._running_commands) >= MAX_CONCURRENT_COMMANDS:
            raise TerminalSecurityError(
                f"Maximum concurrent running commands ({MAX_CONCURRENT_COMMANDS}) reached"
            )

        validate_working_directory(sess.working_dir, self._approved_paths())
        parsed = parse_and_validate_command(command_text)

        cmd_id = str(uuid.uuid4())
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO terminal_commands (
                    id, session_id, device_id, client_request_id, command_text, working_dir,
                    status, is_high_risk, risk_reason, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 'pending_approval', ?, ?, ?)
                """,
                (
                    cmd_id,
                    session_id,
                    device_id,
                    client_request_id,
                    command_text.strip(),
                    sess.working_dir,
                    1 if parsed.is_high_risk else 0,
                    parsed.risk_reason,
                    now,
                ),
            )
            self._conn.execute(
                "UPDATE terminal_sessions SET last_activity_at = ? WHERE id = ?",
                (now, session_id),
            )
        self._log_event(
            event_type="terminal.command_requested",
            success=True,
            device_id=device_id,
            session_id=session_id,
            command_id=cmd_id,
            detail=f"high_risk={parsed.is_high_risk};timeout={timeout_seconds}",
        )
        if not parsed.is_high_risk:
            if self._event_loop is not None and self._event_loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    self.approve_command(cmd_id, timeout_seconds=timeout_seconds),
                    self._event_loop,
                )
        return self.get_command(cmd_id)

    def get_command(self, command_id: str, *, device_id: Optional[str] = None) -> TerminalCommandOut:
        row = self._conn.execute(
            "SELECT * FROM terminal_commands WHERE id = ?",
            (command_id,),
        ).fetchone()
        if row is None:
            raise KeyError("Terminal command not found")
        if device_id is not None and row["device_id"] != device_id:
            raise PermissionError("Terminal command does not belong to this device")
        return self._row_to_command(row)

    def list_commands(
        self,
        *,
        session_id: Optional[str] = None,
        device_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> list[TerminalCommandOut]:
        clauses: list[str] = []
        params: list[Any] = []
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        if device_id:
            clauses.append("device_id = ?")
            params.append(device_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM terminal_commands {where} ORDER BY created_at DESC LIMIT 50",
            tuple(params),
        ).fetchall()
        return [self._row_to_command(r) for r in rows]

    def list_pending_approvals(self) -> list[TerminalCommandOut]:
        return self.list_commands(status="pending_approval")

    async def approve_command(self, command_id: str, *, timeout_seconds: int = 60) -> TerminalCommandOut:
        row = self._conn.execute(
            "SELECT * FROM terminal_commands WHERE id = ?",
            (command_id,),
        ).fetchone()
        if row is None:
            raise KeyError("Terminal command not found")
        if row["status"] != "pending_approval":
            raise TerminalSecurityError("Command is not awaiting approval")

        device = self._device_repo.get_by_id(row["device_id"])
        if device is None or device.status != "active":
            raise PermissionError("Device is revoked or missing")

        sess = self.get_session(row["session_id"])
        if sess.status != "active":
            raise TerminalSecurityError("Terminal session is no longer active")

        if len(self._running_commands) >= MAX_CONCURRENT_COMMANDS:
            raise TerminalSecurityError("Maximum concurrent command limit reached")

        validated_dir = validate_working_directory(row["working_dir"], self._approved_paths())
        parsed = parse_and_validate_command(row["command_text"])

        if parsed.executable.lower() == "cd":
            import os
            from pathlib import Path

            now = _utc_now()
            runtime = ActiveCommandRuntime(
                command_id=command_id,
                session_id=row["session_id"],
                device_id=row["device_id"],
            )
            self._command_buffers[command_id] = runtime
            try:
                if not parsed.args:
                    new_dir = validated_dir
                else:
                    raw_arg = parsed.args[0]
                    cand = Path(raw_arg) if Path(raw_arg).is_absolute() else (validated_dir / raw_arg)
                    resolved_cand = os.path.realpath(cand)
                    new_dir = validate_working_directory(resolved_cand, self._approved_paths())
                with self._conn:
                    self._conn.execute(
                        "UPDATE terminal_sessions SET working_dir = ?, last_activity_at = ? WHERE id = ?",
                        (str(new_dir), now, row["session_id"]),
                    )
                    self._conn.execute(
                        """
                        UPDATE terminal_commands
                        SET status = 'completed', exit_code = 0, approved_at = ?, started_at = ?, finished_at = ?
                        WHERE id = ?
                        """,
                        (now, now, now, command_id),
                    )
                msg = f"{new_dir}\n"
                runtime.append_output("stdout", msg)
                await self._broadcast(
                    row["device_id"],
                    {
                        "type": "terminal.output",
                        "session_id": row["session_id"],
                        "command_id": command_id,
                        "channel": "stdout",
                        "chunk": msg,
                    },
                )
                updated_sess = self.get_session(row["session_id"])
                await self._broadcast(
                    row["device_id"],
                    {"type": "terminal.session_status", "session": updated_sess.model_dump()},
                )
            except TerminalSecurityError as exc:
                err_msg = f"cd denied: {exc}\n"
                runtime.append_output("stderr", err_msg)
                with self._conn:
                    self._conn.execute(
                        """
                        UPDATE terminal_commands
                        SET status = 'failed', exit_code = -1, approved_at = ?, started_at = ?, finished_at = ?
                        WHERE id = ?
                        """,
                        (now, now, now, command_id),
                    )
                await self._broadcast(
                    row["device_id"],
                    {
                        "type": "terminal.output",
                        "session_id": row["session_id"],
                        "command_id": command_id,
                        "channel": "stderr",
                        "chunk": err_msg,
                    },
                )
            final_cmd = self.get_command(command_id)
            await self._broadcast(
                row["device_id"],
                {"type": "terminal.command_status", "command": final_cmd.model_dump()},
            )
            return final_cmd

        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE terminal_commands
                SET status = 'running', approved_at = ?, started_at = ?
                WHERE id = ?
                """,
                (now, now, command_id),
            )
            self._conn.execute(
                """
                UPDATE terminal_sessions
                SET running_command_id = ?, last_activity_at = ?
                WHERE id = ?
                """,
                (command_id, now, row["session_id"]),
            )

        self._log_event(
            event_type="terminal.command_approved",
            success=True,
            device_id=row["device_id"],
            session_id=row["session_id"],
            command_id=command_id,
        )
        if not bool(row["is_high_risk"]):
            self._approved_sessions.add(row["session_id"])

        runtime = ActiveCommandRuntime(
            command_id=command_id,
            session_id=row["session_id"],
            device_id=row["device_id"],
        )
        self._running_commands[command_id] = runtime
        self._command_buffers[command_id] = runtime

        cmd_out = self.get_command(command_id)
        await self._broadcast(row["device_id"], {"type": "terminal.command_status", "command": cmd_out.model_dump()})

        async def _runner() -> None:
            self._log_event(
                event_type="terminal.command_started",
                success=True,
                device_id=row["device_id"],
                session_id=row["session_id"],
                command_id=command_id,
            )

            async def _on_chunk(channel: str, text: str) -> None:
                runtime.append_output(channel, text)
                await self._broadcast(
                    row["device_id"],
                    {
                        "type": "terminal.output",
                        "session_id": row["session_id"],
                        "command_id": command_id,
                        "channel": channel,
                        "chunk": text,
                    },
                )

            # Audit & auto-backup any targeted files/folders before delete commands run
            delete_targets = extract_delete_targets(row["command_text"], validated_dir)
            if delete_targets:
                target_names = ", ".join(str(t) for t in delete_targets[:5])
                self._log_event(
                    event_type="terminal.delete_attempt",
                    success=True,
                    device_id=row["device_id"],
                    session_id=row["session_id"],
                    command_id=command_id,
                    detail=f"targets={target_names}",
                )
                backed_up = backup_delete_targets(delete_targets, command_id)
                for orig_path, bak_path in backed_up:
                    self._log_event(
                        event_type="terminal.file_backed_up",
                        success=True,
                        device_id=row["device_id"],
                        session_id=row["session_id"],
                        command_id=command_id,
                        detail=f"src={orig_path} -> backup={bak_path}",
                    )
                    await _on_chunk("stdout", f"[Backup saved] {orig_path} -> {bak_path}\n")

            try:
                res = await self._executor.run(
                    parsed=parsed,
                    working_dir=validated_dir,
                    timeout_seconds=timeout_seconds,
                    cancel_event=runtime.cancel_event,
                    on_chunk=_on_chunk,
                )
                fin = _utc_now()
                with self._conn:
                    self._conn.execute(
                        """
                        UPDATE terminal_commands
                        SET status = ?, exit_code = ?, output_truncated = ?, finished_at = ?
                        WHERE id = ?
                        """,
                        (res.status, res.exit_code, 1 if res.output_truncated else 0, fin, command_id),
                    )
                    self._conn.execute(
                        """
                        UPDATE terminal_sessions
                        SET running_command_id = NULL, last_activity_at = ?
                        WHERE id = ? AND running_command_id = ?
                        """,
                        (fin, row["session_id"], command_id),
                    )
                self._log_event(
                    event_type=f"terminal.command_{res.status}",
                    success=(res.status == "completed"),
                    device_id=row["device_id"],
                    session_id=row["session_id"],
                    command_id=command_id,
                    detail=f"exit_code={res.exit_code}",
                )
            except Exception as exc:
                fin = _utc_now()
                with self._conn:
                    self._conn.execute(
                        """
                        UPDATE terminal_commands
                        SET status = 'failed', exit_code = -1, finished_at = ?
                        WHERE id = ?
                        """,
                        (fin, command_id),
                    )
                    self._conn.execute(
                        """
                        UPDATE terminal_sessions
                        SET running_command_id = NULL, last_activity_at = ?
                        WHERE id = ? AND running_command_id = ?
                        """,
                        (fin, row["session_id"], command_id),
                    )
                await _on_chunk("stderr", f"Execution error: {exc}\n")
                self._log_event(
                    event_type="terminal.command_failed",
                    success=False,
                    device_id=row["device_id"],
                    session_id=row["session_id"],
                    command_id=command_id,
                    detail="execution_error",
                )
            finally:
                self._running_commands.pop(command_id, None)
                final_cmd = self.get_command(command_id)
                await self._broadcast(
                    row["device_id"],
                    {"type": "terminal.command_status", "command": final_cmd.model_dump()},
                )

        runtime.task = asyncio.create_task(_runner())
        return cmd_out

    async def reject_command(self, command_id: str, *, reason: str | None = None) -> TerminalCommandOut:
        row = self._conn.execute(
            "SELECT * FROM terminal_commands WHERE id = ?",
            (command_id,),
        ).fetchone()
        if row is None:
            raise KeyError("Terminal command not found")
        if row["status"] != "pending_approval":
            raise TerminalSecurityError("Command is not awaiting approval")

        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE terminal_commands
                SET status = 'rejected', finished_at = ?
                WHERE id = ?
                """,
                (now, command_id),
            )
        self._log_event(
            event_type="terminal.command_rejected",
            success=True,
            device_id=row["device_id"],
            session_id=row["session_id"],
            command_id=command_id,
            detail=reason or "Rejected by Windows user",
        )
        cmd_out = self.get_command(command_id)
        await self._broadcast(row["device_id"], {"type": "terminal.command_status", "command": cmd_out.model_dump()})
        return cmd_out

    async def stop_command(self, command_id: str, *, device_id: Optional[str] = None) -> TerminalCommandOut:
        cmd = self.get_command(command_id, device_id=device_id)
        runtime = self._running_commands.get(command_id)
        if runtime is not None:
            runtime.cancel_event.set()
            if runtime.task is not None:
                try:
                    await asyncio.wait_for(runtime.task, timeout=5.0)
                except asyncio.TimeoutError:
                    pass
        elif cmd.status == "pending_approval":
            now = _utc_now()
            with self._conn:
                self._conn.execute(
                    "UPDATE terminal_commands SET status = 'stopped', finished_at = ? WHERE id = ?",
                    (now, command_id),
                )
            self._log_event(
                event_type="terminal.command_stopped",
                success=True,
                device_id=cmd.session_id,
                session_id=cmd.session_id,
                command_id=command_id,
                detail="Cancelled before approval",
            )
        updated = self.get_command(command_id)
        row = self._conn.execute("SELECT device_id FROM terminal_commands WHERE id = ?", (command_id,)).fetchone()
        if row:
            await self._broadcast(row["device_id"], {"type": "terminal.command_status", "command": updated.model_dump()})
        return updated

    async def stop_for_device(self, device_id: str, reason: str = "device_stopped") -> None:
        cmds = [r for r in self._running_commands.values() if r.device_id == device_id]
        for r in cmds:
            r.cancel_event.set()
        for r in cmds:
            if r.task is not None:
                try:
                    await asyncio.wait_for(r.task, timeout=5.0)
                except asyncio.TimeoutError:
                    pass
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE terminal_commands
                SET status = 'stopped', finished_at = ?
                WHERE device_id = ? AND status = 'pending_approval'
                """,
                (now, device_id),
            )
            self._conn.execute(
                """
                UPDATE terminal_sessions
                SET status = 'disconnected', running_command_id = NULL, closed_at = ?
                WHERE device_id = ? AND status = 'active'
                """,
                (now, device_id),
            )
        self._log_event(
            event_type="terminal.device_stopped",
            success=True,
            device_id=device_id,
            detail=reason,
        )

    async def stop_all(self) -> None:
        self._approved_sessions.clear()
        cmds = list(self._running_commands.values())
        for r in cmds:
            r.cancel_event.set()
        for r in cmds:
            if r.task is not None:
                try:
                    await asyncio.wait_for(r.task, timeout=5.0)
                except asyncio.TimeoutError:
                    pass
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE terminal_commands
                SET status = 'stopped', finished_at = ?
                WHERE status IN ('pending_approval', 'running')
                """,
                (now,),
            )
            self._conn.execute(
                """
                UPDATE terminal_sessions
                SET status = 'closed', running_command_id = NULL, closed_at = ?
                WHERE status = 'active'
                """,
                (now,),
            )
        self._log_event(event_type="terminal.stopped_all", success=True)

    # ------------------------------------------------------------------
    # Authenticated WebSocket (/ws/v1/terminal)
    # ------------------------------------------------------------------

    async def _broadcast(self, device_id: str, payload: dict[str, Any]) -> None:
        queues = list(self._ws_subscribers.get(device_id, ()))
        for q in queues:
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    async def handle_terminal_websocket(self, websocket: WebSocket) -> None:
        if self._event_loop is None:
            self._event_loop = asyncio.get_running_loop()
        await websocket.accept()
        device_id: Optional[str] = None
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)

        try:
            raw_auth = await asyncio.wait_for(websocket.receive_json(), timeout=10.0)
            auth = TerminalWsAuthMessage.model_validate(raw_auth)
            device = self._device_repo.get_by_id(auth.device_id)
            if device is None or device.status != "active":
                await websocket.send_json({"type": "error", "detail": "Device revoked or unknown"})
                await websocket.close(code=4401)
                return
            sess = self._session_repo.get_by_id(auth.session_id)
            if sess is None or sess.device_id != device.id or sess.status != "active":
                await websocket.send_json({"type": "error", "detail": "Session inactive"})
                await websocket.close(code=4401)
                return
            try:
                ts_dt = datetime.fromisoformat(auth.timestamp.replace("Z", "+00:00"))
                if abs((datetime.now(timezone.utc) - ts_dt).total_seconds()) > 60:
                    await websocket.send_json({"type": "error", "detail": "Timestamp expired"})
                    await websocket.close(code=4401)
                    return
            except ValueError:
                await websocket.send_json({"type": "error", "detail": "Invalid timestamp"})
                await websocket.close(code=4401)
                return

            msg = f"WS|/ws/v1/terminal|{auth.timestamp}|{auth.session_id}".encode("utf-8")
            if not verify_ed25519_signature(device.public_key, msg, auth.signature):
                await websocket.send_json({"type": "error", "detail": "Invalid signature"})
                await websocket.close(code=4401)
                return

            device_id = device.id
            self._ws_subscribers.setdefault(device_id, set()).add(queue)
            await websocket.send_json({"type": "terminal.ready", "version": "1.0.0"})

            async def _sender() -> None:
                while True:
                    item = await queue.get()
                    await websocket.send_json(item)

            async def _receiver() -> None:
                while True:
                    data = await websocket.receive_json()
                    if isinstance(data, dict) and data.get("type") == "ping":
                        await websocket.send_json({"type": "pong"})

            sender_task = asyncio.create_task(_sender())
            receiver_task = asyncio.create_task(_receiver())
            done, pending = await asyncio.wait(
                {sender_task, receiver_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
            for t in done:
                exc = t.exception()
                if exc and not isinstance(exc, WebSocketDisconnect):
                    raise exc
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.info("Terminal WS ended: %s", exc)
            try:
                await websocket.close(code=4400)
            except Exception:
                pass
        finally:
            if device_id is not None:
                subs = self._ws_subscribers.get(device_id)
                if subs is not None:
                    subs.discard(queue)
                    if not subs:
                        self._ws_subscribers.pop(device_id, None)
                        await self.stop_for_device(device_id, reason="ws_disconnected")
