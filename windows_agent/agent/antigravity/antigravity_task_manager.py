"""Persistent Antigravity project manager, sequential task queue, and WebSocket hub."""

from __future__ import annotations

import asyncio
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import WebSocket, WebSocketDisconnect

from agent.antigravity.antigravity_adapter import AntigravityAdapter
from agent.antigravity.antigravity_controller import AntigravityAutomationError
from agent.antigravity.antigravity_models import (
    AntigravityProjectOut,
    AntigravityQueueOut,
    AntigravityStatusOut,
    AntigravityTaskOut,
    AntigravityWsAuthMessage,
)
from agent.database.repositories import DeviceRepository, SessionRepository
from agent.logging_setup import get_logger
from agent.security.crypto import verify_ed25519_signature
from agent.terminal.terminal_security import (
    TerminalSecurityError,
    canonicalize_approved_directory,
    validate_working_directory,
)

logger = get_logger("antigravity.task_manager")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AntigravityTaskManager:
    """Manages approved Antigravity projects, Windows prompt approval, and sequential queue execution."""

    def __init__(
        self,
        *,
        conn: sqlite3.Connection,
        device_repo: DeviceRepository,
        session_repo: SessionRepository,
        adapter: Optional[AntigravityAdapter] = None,
    ) -> None:
        self._conn = conn
        self._device_repo = device_repo
        self._session_repo = session_repo
        self._adapter = adapter or AntigravityAdapter()
        self._automation_active = False
        self._ws_subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._event_loop: Optional[asyncio.AbstractEventLoop] = None
        self._ensure_queue_row()
        self._recover_stale_tasks()

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._event_loop = loop

    def run_threadsafe(self, coro: Any) -> Any:
        if self._event_loop is not None and self._event_loop.is_running():
            return asyncio.run_coroutine_threadsafe(coro, self._event_loop)
        return asyncio.run(coro)

    def _ensure_queue_row(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO antigravity_queue (id, state, current_task_id, updated_at)
                VALUES ('default', 'running', NULL, ?)
                """,
                (_utc_now(),),
            )

    def _recover_stale_tasks(self) -> None:
        now = _utc_now()
        with self._conn:
            cur = self._conn.execute(
                """
                UPDATE antigravity_tasks
                SET status = 'needs_attention',
                    error_message = 'Windows Agent restarted while task was in progress; verify state before retrying.'
                WHERE status IN ('submitting', 'running')
                """
            )
            if cur.rowcount > 0:
                self._conn.execute(
                    """
                    UPDATE antigravity_queue
                    SET state = 'paused', current_task_id = NULL, updated_at = ?
                    WHERE id = 'default'
                    """,
                    (now,),
                )

    def _log_event(
        self,
        *,
        event_type: str,
        success: bool,
        task_id: str | None = None,
        project_id: str | None = None,
        device_id: str | None = None,
        detail: str | None = None,
    ) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO antigravity_events (task_id, project_id, device_id, event_type, success, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (task_id, project_id, device_id, event_type, 1 if success else 0, detail, _utc_now()),
            )

    # ------------------------------------------------------------------
    # Projects (Windows-approved directories)
    # ------------------------------------------------------------------

    def register_project(self, raw_path: str, name: str | None = None) -> AntigravityProjectOut:
        resolved = canonicalize_approved_directory(raw_path)
        proj_name = (name or resolved.name or str(resolved)).strip()
        now = _utc_now()
        existing = self._conn.execute(
            "SELECT id, created_at FROM antigravity_projects WHERE path = ?",
            (str(resolved),),
        ).fetchone()
        if existing:
            pid = existing["id"]
            created_at = existing["created_at"]
            with self._conn:
                self._conn.execute(
                    """
                    UPDATE antigravity_projects
                    SET name = ?, is_active = 1, updated_at = ?
                    WHERE id = ?
                    """,
                    (proj_name, now, pid),
                )
        else:
            pid = str(uuid.uuid4())
            created_at = now
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO antigravity_projects (id, name, path, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, 1, ?, ?)
                    """,
                    (pid, proj_name, str(resolved), now, now),
                )
        self._log_event(event_type="antigravity.project_registered", success=True, project_id=pid)
        self._notify_projects_changed()
        return AntigravityProjectOut(
            id=pid,
            name=proj_name,
            path=str(resolved),
            is_active=True,
            created_at=created_at,
        )

    def remove_project(self, project_id: str) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE antigravity_projects SET is_active = 0, updated_at = ? WHERE id = ?",
                (_utc_now(), project_id),
            )
        self._log_event(event_type="antigravity.project_removed", success=True, project_id=project_id)
        self._notify_projects_changed()

    def _notify_projects_changed(self) -> None:
        if self._event_loop is None or not self._event_loop.is_running():
            return
        projects = [p.model_dump() for p in self.list_projects()]
        payload = {"type": "antigravity.projects_updated", "projects": projects}
        for queues in list(self._ws_subscribers.values()):
            for q in list(queues):
                try:
                    self._event_loop.call_soon_threadsafe(q.put_nowait, payload)
                except Exception:
                    pass

    def list_projects(self) -> list[AntigravityProjectOut]:
        rows = self._conn.execute(
            """
            SELECT id, name, path, is_active, created_at
            FROM antigravity_projects
            WHERE is_active = 1
            ORDER BY name COLLATE NOCASE ASC
            """
        ).fetchall()
        return [
            AntigravityProjectOut(
                id=r["id"],
                name=r["name"],
                path=r["path"],
                is_active=bool(r["is_active"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def get_project(self, project_id: str) -> AntigravityProjectOut:
        row = self._conn.execute(
            "SELECT * FROM antigravity_projects WHERE id = ? AND is_active = 1",
            (project_id,),
        ).fetchone()
        if row is None:
            raise TerminalSecurityError("Selected project is not approved or does not exist")
        approved = [p.path for p in self.list_projects()]
        validate_working_directory(row["path"], approved)
        return AntigravityProjectOut(
            id=row["id"],
            name=row["name"],
            path=row["path"],
            is_active=bool(row["is_active"]),
            created_at=row["created_at"],
        )

    # ------------------------------------------------------------------
    # Antigravity status & launch
    # ------------------------------------------------------------------

    def get_status(self) -> AntigravityStatusOut:
        det = self._adapter.get_detection()
        q = self._conn.execute("SELECT state, current_task_id FROM antigravity_queue WHERE id = 'default'").fetchone()
        return AntigravityStatusOut(
            installed=det.installed,
            running=det.running,
            executable_path=det.executable_path,
            active_workspace=det.active_workspace,
            window_title=det.window_title,
            automation_active=self._automation_active,
            queue_state=q["state"] if q else "running",
            current_task_id=q["current_task_id"] if q else None,
        )

    def launch_project(self, project_id: Optional[str] = None, *, device_id: Optional[str] = None) -> AntigravityStatusOut:
        proj_path: Optional[Path] = None
        if project_id:
            proj = self.get_project(project_id)
            proj_path = Path(proj.path)
        self._adapter.launch(project_path=proj_path)
        self._log_event(
            event_type="antigravity.launched",
            success=True,
            project_id=project_id,
            device_id=device_id,
        )
        return self.get_status()

    # ------------------------------------------------------------------
    # Tasks & sequential queue
    # ------------------------------------------------------------------

    def _row_to_task(self, r: sqlite3.Row) -> AntigravityTaskOut:
        return AntigravityTaskOut(
            task_id=r["id"],
            project_id=r["project_id"],
            project_name=r["project_name"],
            prompt_text=r["prompt_text"],
            status=r["status"],
            queue_position=r["queue_position"],
            result_summary=r["result_summary"],
            error_message=r["error_message"],
            confidence_score=float(r["confidence_score"] or 0.0),
            created_at=r["created_at"],
            approved_at=r["approved_at"],
            submitted_at=r["submitted_at"],
            completed_at=r["completed_at"],
        )

    def get_task(self, task_id: str, *, device_id: Optional[str] = None) -> AntigravityTaskOut:
        row = self._conn.execute(
            """
            SELECT t.*, p.name AS project_name
            FROM antigravity_tasks t
            JOIN antigravity_projects p ON p.id = t.project_id
            WHERE t.id = ?
            """,
            (task_id,),
        ).fetchone()
        if row is None:
            raise KeyError("Antigravity task not found")
        if device_id is not None and row["device_id"] != device_id:
            raise PermissionError("Task belongs to another device")
        return self._row_to_task(row)

    def list_tasks(self, *, device_id: Optional[str] = None) -> list[AntigravityTaskOut]:
        if device_id:
            rows = self._conn.execute(
                """
                SELECT t.*, p.name AS project_name
                FROM antigravity_tasks t
                JOIN antigravity_projects p ON p.id = t.project_id
                WHERE t.device_id = ?
                ORDER BY t.queue_position ASC, t.created_at DESC
                LIMIT 100
                """,
                (device_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT t.*, p.name AS project_name
                FROM antigravity_tasks t
                JOIN antigravity_projects p ON p.id = t.project_id
                ORDER BY t.queue_position ASC, t.created_at DESC
                LIMIT 100
                """
            ).fetchall()
        return [self._row_to_task(r) for r in rows]

    def list_pending_approvals(self) -> list[AntigravityTaskOut]:
        rows = self._conn.execute(
            """
            SELECT t.*, p.name AS project_name
            FROM antigravity_tasks t
            JOIN antigravity_projects p ON p.id = t.project_id
            WHERE t.status = 'waiting_for_approval'
            ORDER BY t.queue_position ASC, t.created_at ASC
            """
        ).fetchall()
        return [self._row_to_task(r) for r in rows]

    def get_queue(self, *, device_id: Optional[str] = None) -> AntigravityQueueOut:
        q = self._conn.execute("SELECT state, current_task_id FROM antigravity_queue WHERE id = 'default'").fetchone()
        return AntigravityQueueOut(
            state=q["state"] if q else "running",
            current_task_id=q["current_task_id"] if q else None,
            tasks=self.list_tasks(device_id=device_id),
        )

    def submit_task(
        self,
        *,
        device_id: str,
        project_id: str,
        prompt_text: str,
        client_request_id: str,
    ) -> AntigravityTaskOut:
        # Validate project exists & is canonical approved directory
        self.get_project(project_id)

        prompt = prompt_text.strip()
        if not prompt:
            raise TerminalSecurityError("Prompt cannot be empty")

        # Idempotency check
        existing = self._conn.execute(
            "SELECT id FROM antigravity_tasks WHERE device_id = ? AND client_request_id = ?",
            (device_id, client_request_id),
        ).fetchone()
        if existing is not None:
            return self.get_task(existing["id"], device_id=device_id)

        max_pos_row = self._conn.execute("SELECT COALESCE(MAX(queue_position), 0) AS mp FROM antigravity_tasks").fetchone()
        next_pos = int(max_pos_row["mp"]) + 1
        q = self._conn.execute("SELECT state, current_task_id FROM antigravity_queue WHERE id = 'default'").fetchone()
        # First active task waits for Windows approval; subsequent ones stay queued until prior finishes
        has_active = bool(q and q["current_task_id"]) or bool(
            self._conn.execute(
                "SELECT 1 FROM antigravity_tasks WHERE status IN ('waiting_for_approval', 'submitting', 'running') LIMIT 1"
            ).fetchone()
        )
        initial_status = "queued" if has_active else "waiting_for_approval"

        tid = str(uuid.uuid4())
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO antigravity_tasks (
                    id, project_id, device_id, client_request_id, prompt_text, status, queue_position, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (tid, project_id, device_id, client_request_id, prompt, initial_status, next_pos, now),
            )
        self._log_event(
            event_type="antigravity.task_queued",
            success=True,
            task_id=tid,
            project_id=project_id,
            device_id=device_id,
            detail=f"status={initial_status}",
        )
        return self.get_task(tid)

    async def approve_task(self, task_id: str) -> AntigravityTaskOut:
        row = self._conn.execute("SELECT * FROM antigravity_tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise KeyError("Antigravity task not found")
        if row["status"] not in ("waiting_for_approval", "queued"):
            raise TerminalSecurityError(f"Task cannot be approved from status '{row['status']}'")

        q = self._conn.execute("SELECT state, current_task_id FROM antigravity_queue WHERE id = 'default'").fetchone()
        if q and q["current_task_id"] and q["current_task_id"] != task_id:
            raise TerminalSecurityError("Another Antigravity task is currently running")

        device = self._device_repo.get_by_id(row["device_id"])
        if device is None or device.status != "active":
            raise PermissionError("Device is revoked or missing")

        # Revalidate project before submission
        self.get_project(row["project_id"])

        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE antigravity_tasks
                SET status = 'submitting', approved_at = ?
                WHERE id = ?
                """,
                (now, task_id),
            )
            self._conn.execute(
                """
                UPDATE antigravity_queue
                SET current_task_id = ?, updated_at = ?
                WHERE id = 'default'
                """,
                (task_id, now),
            )
        self._log_event(
            event_type="antigravity.task_approved",
            success=True,
            task_id=task_id,
            project_id=row["project_id"],
            device_id=row["device_id"],
        )

        self._automation_active = True
        try:
            assessment = self._adapter.submit_prompt(row["prompt_text"])
            sub_now = _utc_now()
            with self._conn:
                self._conn.execute(
                    """
                    UPDATE antigravity_tasks
                    SET status = ?, submitted_at = ?, result_summary = ?, confidence_score = ?
                    WHERE id = ?
                    """,
                    (assessment.status, sub_now, assessment.summary, assessment.confidence, task_id),
                )
                if assessment.status == "needs_attention":
                    self._conn.execute(
                        "UPDATE antigravity_queue SET state = 'paused', current_task_id = NULL, updated_at = ? WHERE id = 'default'",
                        (sub_now,),
                    )
            self._log_event(
                event_type=f"antigravity.task_{assessment.status}",
                success=(assessment.status in ("running", "completed")),
                task_id=task_id,
                project_id=row["project_id"],
                device_id=row["device_id"],
            )
        except AntigravityAutomationError as exc:
            err_now = _utc_now()
            with self._conn:
                self._conn.execute(
                    """
                    UPDATE antigravity_tasks
                    SET status = 'needs_attention', error_message = ?, confidence_score = 0.0
                    WHERE id = ?
                    """,
                    (str(exc), task_id),
                )
                self._conn.execute(
                    "UPDATE antigravity_queue SET state = 'paused', current_task_id = NULL, updated_at = ? WHERE id = 'default'",
                    (err_now,),
                )
            self._log_event(
                event_type="antigravity.task_needs_attention",
                success=False,
                task_id=task_id,
                project_id=row["project_id"],
                device_id=row["device_id"],
                detail=str(exc),
            )
        finally:
            self._automation_active = False

        updated = self.get_task(task_id)
        await self._broadcast_all(row["device_id"])
        return updated

    async def reject_task(self, task_id: str, *, reason: str = "Rejected by Windows user") -> AntigravityTaskOut:
        row = self._conn.execute("SELECT * FROM antigravity_tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise KeyError("Antigravity task not found")
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE antigravity_tasks
                SET status = 'cancelled', error_message = ?, completed_at = ?
                WHERE id = ?
                """,
                (reason, now, task_id),
            )
        self._log_event(
            event_type="antigravity.task_rejected",
            success=True,
            task_id=task_id,
            device_id=row["device_id"],
            detail=reason,
        )
        await self._advance_queue_if_idle()
        await self._broadcast_all(row["device_id"])
        return self.get_task(task_id)

    async def mark_task_completed(self, task_id: str, *, summary: str = "Completed") -> AntigravityTaskOut:
        row = self._conn.execute("SELECT * FROM antigravity_tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise KeyError("Antigravity task not found")
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE antigravity_tasks
                SET status = 'completed', result_summary = ?, confidence_score = 1.0, completed_at = ?
                WHERE id = ?
                """,
                (summary, now, task_id),
            )
            self._conn.execute(
                "UPDATE antigravity_queue SET current_task_id = NULL, updated_at = ? WHERE id = 'default' AND current_task_id = ?",
                (now, task_id),
            )
        self._log_event(
            event_type="antigravity.task_completed",
            success=True,
            task_id=task_id,
            device_id=row["device_id"],
        )
        await self._advance_queue_if_idle()
        await self._broadcast_all(row["device_id"])
        return self.get_task(task_id)

    async def mark_task_failed(self, task_id: str, *, error_message: str = "Task failed") -> AntigravityTaskOut:
        row = self._conn.execute("SELECT * FROM antigravity_tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise KeyError("Antigravity task not found")
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE antigravity_tasks
                SET status = 'failed', error_message = ?, confidence_score = 1.0, completed_at = ?
                WHERE id = ?
                """,
                (error_message, now, task_id),
            )
            self._conn.execute(
                "UPDATE antigravity_queue SET state = 'paused', current_task_id = NULL, updated_at = ? WHERE id = 'default' AND current_task_id = ?",
                (now, task_id),
            )
        self._log_event(
            event_type="antigravity.task_failed",
            success=False,
            task_id=task_id,
            device_id=row["device_id"],
            detail=error_message,
        )
        await self._broadcast_all(row["device_id"])
        return self.get_task(task_id)

    async def mark_task_needs_attention(self, task_id: str, *, reason: str = "Needs user attention") -> AntigravityTaskOut:
        row = self._conn.execute("SELECT * FROM antigravity_tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise KeyError("Antigravity task not found")
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE antigravity_tasks
                SET status = 'needs_attention', error_message = ?, confidence_score = 0.2
                WHERE id = ?
                """,
                (reason, task_id),
            )
            self._conn.execute(
                "UPDATE antigravity_queue SET state = 'paused', current_task_id = NULL, updated_at = ? WHERE id = 'default'",
                (now,),
            )
        self._log_event(
            event_type="antigravity.task_needs_attention",
            success=False,
            task_id=task_id,
            device_id=row["device_id"],
            detail=reason,
        )
        await self._broadcast_all(row["device_id"])
        return self.get_task(task_id)

    async def cancel_task(self, task_id: str, *, device_id: Optional[str] = None) -> AntigravityTaskOut:
        task = self.get_task(task_id, device_id=device_id)
        if task.status in ("completed", "cancelled"):
            return task
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE antigravity_tasks
                SET status = 'cancelled', completed_at = ?
                WHERE id = ?
                """,
                (now, task_id),
            )
            self._conn.execute(
                "UPDATE antigravity_queue SET current_task_id = NULL, updated_at = ? WHERE id = 'default' AND current_task_id = ?",
                (now, task_id),
            )
        row = self._conn.execute("SELECT device_id FROM antigravity_tasks WHERE id = ?", (task_id,)).fetchone()
        dev_id = row["device_id"] if row else None
        self._log_event(event_type="antigravity.task_cancelled", success=True, task_id=task_id, device_id=dev_id)
        await self._advance_queue_if_idle()
        if dev_id:
            await self._broadcast_all(dev_id)
        return self.get_task(task_id)

    async def reorder_task(self, task_id: str, new_position: int, *, device_id: Optional[str] = None) -> AntigravityQueueOut:
        task = self.get_task(task_id, device_id=device_id)
        if task.status not in ("queued", "paused"):
            raise TerminalSecurityError("Only queued or paused tasks can be reordered")
        with self._conn:
            self._conn.execute(
                "UPDATE antigravity_tasks SET queue_position = ? WHERE id = ?",
                (new_position, task_id),
            )
        row = self._conn.execute("SELECT device_id FROM antigravity_tasks WHERE id = ?", (task_id,)).fetchone()
        if row:
            await self._broadcast_all(row["device_id"])
        return self.get_queue(device_id=device_id)

    async def pause_queue(self, *, device_id: Optional[str] = None) -> AntigravityQueueOut:
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                "UPDATE antigravity_queue SET state = 'paused', updated_at = ? WHERE id = 'default'",
                (now,),
            )
        self._log_event(event_type="antigravity.queue_paused", success=True, device_id=device_id)
        if device_id:
            await self._broadcast_all(device_id)
        return self.get_queue(device_id=device_id)

    async def resume_queue(self, *, device_id: Optional[str] = None) -> AntigravityQueueOut:
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                "UPDATE antigravity_queue SET state = 'running', updated_at = ? WHERE id = 'default'",
                (now,),
            )
        self._log_event(event_type="antigravity.queue_resumed", success=True, device_id=device_id)
        await self._advance_queue_if_idle()
        if device_id:
            await self._broadcast_all(device_id)
        return self.get_queue(device_id=device_id)

    async def _advance_queue_if_idle(self) -> None:
        q = self._conn.execute("SELECT state, current_task_id FROM antigravity_queue WHERE id = 'default'").fetchone()
        if not q or q["state"] != "running" or q["current_task_id"] is not None:
            return
        in_flight = self._conn.execute(
            "SELECT 1 FROM antigravity_tasks WHERE status IN ('waiting_for_approval', 'submitting', 'running') LIMIT 1"
        ).fetchone()
        if in_flight is not None:
            return
        nxt = self._conn.execute(
            """
            SELECT id, device_id FROM antigravity_tasks
            WHERE status = 'queued'
            ORDER BY queue_position ASC, created_at ASC
            LIMIT 1
            """
        ).fetchone()
        if nxt is not None:
            with self._conn:
                self._conn.execute(
                    "UPDATE antigravity_tasks SET status = 'waiting_for_approval' WHERE id = ?",
                    (nxt["id"],),
                )
            self._log_event(
                event_type="antigravity.task_ready_for_approval",
                success=True,
                task_id=nxt["id"],
                device_id=nxt["device_id"],
            )

    def stop_automation(self) -> None:
        self._adapter.stop_automation()
        self._automation_active = False
        self._log_event(event_type="antigravity.automation_stopped", success=True)

    # ------------------------------------------------------------------
    # Authenticated WebSocket (/ws/v1/antigravity)
    # ------------------------------------------------------------------

    async def _broadcast_all(self, device_id: str) -> None:
        queue_out = self.get_queue(device_id=device_id)
        status_out = self.get_status()
        payload = {
            "type": "antigravity.queue_status",
            "queue": queue_out.model_dump(),
            "status": status_out.model_dump(),
        }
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

    async def handle_antigravity_websocket(self, websocket: WebSocket) -> None:
        if self._event_loop is None:
            self._event_loop = asyncio.get_running_loop()
        await websocket.accept()
        device_id: Optional[str] = None
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=128)

        try:
            raw_auth = await asyncio.wait_for(websocket.receive_json(), timeout=10.0)
            auth = AntigravityWsAuthMessage.model_validate(raw_auth)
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

            msg = f"WS|/ws/v1/antigravity|{auth.timestamp}|{auth.session_id}".encode("utf-8")
            if not verify_ed25519_signature(device.public_key, msg, auth.signature):
                await websocket.send_json({"type": "error", "detail": "Invalid signature"})
                await websocket.close(code=4401)
                return

            device_id = device.id
            self._ws_subscribers.setdefault(device_id, set()).add(queue)
            await websocket.send_json({"type": "antigravity.ready", "version": "1.0.0"})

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
            logger.info("Antigravity WS ended: %s", exc)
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
