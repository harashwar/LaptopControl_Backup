"""Phase 6 MediaService: coordinates screenshots, recordings, SQLite persistence, and /ws/v1/media."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import WebSocket, WebSocketDisconnect

from agent.database.repositories import DeviceRepository, SessionRepository
from agent.logging_setup import get_logger
from agent.media.media_models import (
    MediaItemOut,
    MediaWsAuthMessage,
    RecordingStatusOut,
    StorageUsageOut,
)
from agent.media.media_storage import MediaStorage, MediaStorageError, MediaUnsupportedError
from agent.media.screen_recording_manager import RecordingSession, ScreenRecordingManager
from agent.media.screenshot_manager import ScreenshotManager
from agent.security.crypto import verify_ed25519_signature

logger = get_logger("media.service")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MediaService:
    """High-level coordinator for Phase 6 screenshots, screen recordings, and WebSocket events."""

    def __init__(
        self,
        *,
        conn: sqlite3.Connection,
        device_repo: DeviceRepository,
        session_repo: SessionRepository,
        storage: Optional[MediaStorage] = None,
        screenshot_mgr: Optional[ScreenshotManager] = None,
        recording_mgr: Optional[ScreenRecordingManager] = None,
    ) -> None:
        self._conn = conn
        self._device_repo = device_repo
        self._session_repo = session_repo
        self.storage = storage or MediaStorage()
        self.screenshots = screenshot_mgr or ScreenshotManager(self.storage)
        self.recordings = recording_mgr or ScreenRecordingManager(
            self.storage,
            on_recording_finished=self._on_recording_finished,
        )
        self._ws_subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._event_loop: Optional[asyncio.AbstractEventLoop] = None
        self._last_notice: Optional[str] = None
        self._recover_incomplete_media()

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._event_loop = loop

    def _recover_incomplete_media(self) -> None:
        self.storage.cleanup_temporary()
        with self._conn:
            self._conn.execute(
                """
                UPDATE media_items
                SET status = 'failed'
                WHERE status IN ('capturing', 'recording', 'finalizing')
                """
            )

    def _log_event(
        self,
        *,
        event_type: str,
        media_id: str | None = None,
        device_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO media_events (event_type, media_id, device_id, timestamp, details_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    event_type,
                    media_id,
                    device_id,
                    _utc_now(),
                    json.dumps(details) if details else None,
                ),
            )

    @property
    def last_notice(self) -> Optional[str]:
        return self._last_notice

    def storage_usage(self) -> StorageUsageOut:
        used, limit, warn = self.storage.storage_usage()
        return StorageUsageOut(used_bytes=used, limit_bytes=limit, warning=warn)

    # ------------------------------------------------------------------
    # Screenshots
    # ------------------------------------------------------------------

    def capture_screenshot(
        self,
        *,
        device_id: str,
        fmt: str = "jpeg",
        quality: int = 88,
    ) -> MediaItemOut:
        cap = self.screenshots.capture(fmt=fmt, quality=quality)
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO media_items (
                    id, filename, media_type, relative_path, mime_type,
                    file_size, width, height, duration_seconds, sha256,
                    monitor_info, created_at, status
                )
                VALUES (?, ?, 'screenshot', ?, ?, ?, ?, ?, 0.0, ?, ?, ?, 'ready')
                """,
                (
                    cap.media_id,
                    cap.filename,
                    cap.relative_path,
                    cap.mime_type,
                    cap.file_size,
                    cap.width,
                    cap.height,
                    cap.sha256,
                    cap.monitor_info,
                    cap.created_at,
                ),
            )
        self._last_notice = f"Screenshot captured ({cap.width}x{cap.height}) at {cap.created_at[:19]}"
        self._log_event(
            event_type="media.screenshot_captured",
            media_id=cap.media_id,
            device_id=device_id,
            details={"width": cap.width, "height": cap.height, "format": fmt},
        )
        item = self.get_media_item(cap.media_id)
        self._notify_ws(device_id, {"type": "media.item_added", "item": item.model_dump()})
        return item

    # ------------------------------------------------------------------
    # Screen Recording
    # ------------------------------------------------------------------

    def request_recording(
        self,
        *,
        device_id: str,
        device_name: str,
        fps: int = 15,
        max_width: int = 1920,
        max_height: int = 1080,
    ) -> RecordingStatusOut:
        if sys.platform != "win32":
            raise MediaUnsupportedError("Windows screen recording is not supported on this platform")
        sess = self.recordings.request_recording(
            device_id=device_id,
            device_name=device_name,
            fps=fps,
            max_width=max_width,
            max_height=max_height,
        )
        self._log_event(
            event_type="media.recording_requested",
            media_id=None,
            device_id=device_id,
            details={"recording_id": sess.recording_id, "fps": fps, "max_width": max_width, "max_height": max_height},
        )
        return self.get_recording_status()

    def approve_recording(self, recording_id: str) -> RecordingStatusOut:
        sess = self.recordings.approve_recording(recording_id)
        self._log_event(
            event_type="media.recording_approved",
            media_id=None,
            device_id=sess.device_id,
            details={"recording_id": sess.recording_id},
        )
        st = self.get_recording_status()
        self._notify_ws(sess.device_id, {"type": "media.recording_status", "status": st.model_dump()})
        return st

    def reject_recording(self, recording_id: str) -> RecordingStatusOut:
        sess = self.recordings.reject_recording(recording_id)
        self._log_event(
            event_type="media.recording_rejected",
            media_id=None,
            device_id=sess.device_id,
            details={"recording_id": sess.recording_id},
        )
        st = self.get_recording_status()
        self._notify_ws(sess.device_id, {"type": "media.recording_status", "status": st.model_dump()})
        return st

    def start_recording(self, recording_id: str, *, device_id: Optional[str] = None) -> RecordingStatusOut:
        sess = self.recordings.start_recording(recording_id, device_id=device_id)
        with self._conn:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO media_items (
                    id, filename, media_type, relative_path, mime_type,
                    file_size, width, height, duration_seconds, sha256,
                    monitor_info, created_at, status
                )
                VALUES (?, ?, 'recording', ?, 'video/mp4', 0, ?, ?, 0.0, '', 'Primary', ?, 'recording')
                """,
                (sess.media_id, sess.filename, sess.relative_path, sess.width, sess.height, sess.created_at),
            )
        self._log_event(
            event_type="media.recording_started",
            media_id=sess.media_id,
            device_id=sess.device_id,
        )
        st = self.get_recording_status()
        self._notify_ws(sess.device_id, {"type": "media.recording_status", "status": st.model_dump()})
        return st

    def stop_recording(self, recording_id: Optional[str] = None, *, device_id: Optional[str] = None) -> RecordingStatusOut:
        sess = self.recordings.stop_recording(recording_id, device_id=device_id)
        if sess is not None:
            has_row = self._conn.execute(
                "SELECT 1 FROM media_items WHERE id = ?",
                (sess.media_id,),
            ).fetchone()
            self._log_event(
                event_type="media.recording_stopped",
                media_id=sess.media_id if has_row else None,
                device_id=sess.device_id,
                details={"status": sess.status, "duration": round(sess.duration_seconds, 2)},
            )
            st = self.get_recording_status()
            self._notify_ws(sess.device_id, {"type": "media.recording_status", "status": st.model_dump()})
            return st
        return self.get_recording_status()

    def _on_recording_finished(self, sess: RecordingSession) -> None:
        with self._conn:
            self._conn.execute(
                """
                UPDATE media_items
                SET status = ?, file_size = ?, width = ?, height = ?, duration_seconds = ?, sha256 = ?,
                    monitor_info = ?
                WHERE id = ?
                """,
                (
                    sess.status,
                    sess.file_size,
                    sess.width,
                    sess.height,
                    round(sess.duration_seconds, 2),
                    sess.sha256,
                    f"Primary ({sess.width}x{sess.height})",
                    sess.media_id,
                ),
            )
        st = self.get_recording_status()
        self._notify_ws(sess.device_id, {"type": "media.recording_status", "status": st.model_dump()})
        if sess.status == "ready":
            item = self.get_media_item(sess.media_id)
            self._notify_ws(sess.device_id, {"type": "media.item_added", "item": item.model_dump()})

    def get_recording_status(self) -> RecordingStatusOut:
        sess = self.recordings.current_session()
        if sess is None:
            return RecordingStatusOut(status="idle")
        return RecordingStatusOut(
            recording_id=sess.recording_id,
            media_id=sess.media_id,
            status=sess.status,  # type: ignore[arg-type]
            device_id=sess.device_id,
            device_name=sess.device_name,
            duration_seconds=round(sess.duration_seconds, 2),
            fps=sess.fps,
            width=sess.width,
            height=sess.height,
            error_message=sess.error_message,
        )

    def stop_for_device(self, device_id: str) -> None:
        sess = self.recordings.current_session()
        if sess and sess.device_id == device_id and sess.status in ("pending_approval", "approved", "recording"):
            self.stop_recording(sess.recording_id, device_id=device_id)

    def stop_all(self) -> None:
        sess = self.recordings.current_session()
        if sess and sess.status in ("pending_approval", "approved", "recording"):
            self.stop_recording(sess.recording_id)
        self.storage.cleanup_temporary()

    # ------------------------------------------------------------------
    # Media Library & File Access
    # ------------------------------------------------------------------

    def _row_to_item(self, r: sqlite3.Row) -> MediaItemOut:
        return MediaItemOut(
            id=r["id"],
            filename=r["filename"],
            media_type=r["media_type"],
            mime_type=r["mime_type"],
            file_size=r["file_size"],
            width=r["width"],
            height=r["height"],
            duration_seconds=float(r["duration_seconds"] or 0.0),
            sha256=r["sha256"],
            monitor_info=r["monitor_info"],
            created_at=r["created_at"],
            status=r["status"],
        )

    def list_media(self, *, media_type: Optional[str] = None) -> list[MediaItemOut]:
        if media_type:
            rows = self._conn.execute(
                """
                SELECT * FROM media_items
                WHERE status != 'deleted' AND media_type = ?
                ORDER BY created_at DESC LIMIT 200
                """,
                (media_type,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT * FROM media_items
                WHERE status != 'deleted'
                ORDER BY created_at DESC LIMIT 200
                """
            ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def get_media_item(self, media_id: str) -> MediaItemOut:
        row = self._conn.execute(
            "SELECT * FROM media_items WHERE id = ? AND status != 'deleted'",
            (media_id,),
        ).fetchone()
        if row is None:
            raise KeyError("Media item not found")
        return self._row_to_item(row)

    def get_media_file(self, media_id: str) -> tuple[MediaItemOut, Path]:
        row = self._conn.execute(
            "SELECT * FROM media_items WHERE id = ? AND status != 'deleted'",
            (media_id,),
        ).fetchone()
        if row is None:
            raise KeyError("Media item not found")
        item = self._row_to_item(row)
        if item.status != "ready":
            raise MediaStorageError(f"Media item is not ready (status={item.status})")
        file_path = self.storage.resolve_relative_path(row["relative_path"])
        if not file_path.exists() or not file_path.is_file():
            raise FileNotFoundError("Media file missing on disk")
        return item, file_path

    def delete_media(self, media_id: str, *, device_id: Optional[str] = None) -> None:
        row = self._conn.execute(
            "SELECT * FROM media_items WHERE id = ? AND status != 'deleted'",
            (media_id,),
        ).fetchone()
        if row is None:
            raise KeyError("Media item not found")
        if row["status"] in ("recording", "finalizing"):
            raise MediaStorageError("Cannot delete an active recording")

        file_path = self.storage.resolve_relative_path(row["relative_path"])
        if file_path.exists() and file_path.is_file():
            file_path.unlink()

        with self._conn:
            self._conn.execute(
                "UPDATE media_items SET status = 'deleted' WHERE id = ?",
                (media_id,),
            )
        self._log_event(
            event_type="media.deleted",
            media_id=media_id,
            device_id=device_id,
        )

    # ------------------------------------------------------------------
    # Authenticated WebSocket (/ws/v1/media)
    # ------------------------------------------------------------------

    def _notify_ws(self, device_id: str, payload: dict[str, Any]) -> None:
        if self._event_loop is None or not self._event_loop.is_running():
            return
        for q in list(self._ws_subscribers.get(device_id, ())):
            try:
                self._event_loop.call_soon_threadsafe(q.put_nowait, payload)
            except Exception:
                pass

    async def handle_media_websocket(self, websocket: WebSocket) -> None:
        if self._event_loop is None:
            self._event_loop = asyncio.get_running_loop()
        await websocket.accept()
        device_id: Optional[str] = None
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=128)

        try:
            raw_auth = await asyncio.wait_for(websocket.receive_json(), timeout=10.0)
            auth = MediaWsAuthMessage.model_validate(raw_auth)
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

            msg = f"WS|/ws/v1/media|{auth.timestamp}|{auth.session_id}".encode("utf-8")
            if not verify_ed25519_signature(device.public_key, msg, auth.signature):
                await websocket.send_json({"type": "error", "detail": "Invalid signature"})
                await websocket.close(code=4401)
                return

            device_id = device.id
            self._ws_subscribers.setdefault(device_id, set()).add(queue)
            await websocket.send_json({"type": "media.ready", "version": "1.0.0"})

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
            logger.info("Media WS ended: %s", exc)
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
