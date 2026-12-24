"""Screen-sharing session manager, adaptive quality controller, and binary framing."""

from __future__ import annotations

import asyncio
import struct
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import WebSocket

from agent.database.repositories import ConnectionEventRepository
from agent.logging_setup import get_logger
from agent.stream.capture import CapturedFrame, ScreenCaptureError, ScreenCaptureService

logger = get_logger("stream.manager")

# Binary frame header: Magic 'LC' (2B) + seq (uint32) + ts_ms (uint64) + width (uint16) + height (uint16) + quality (uint8)
FRAME_HEADER_STRUCT = struct.Struct(">2sIQHHB")
FRAME_MAGIC = b"LC"


def pack_binary_frame(seq: int, ts_ms: int, frame: CapturedFrame) -> bytes:
    """Pack a captured frame with its binary sequence/timestamp/dimension header."""
    header = FRAME_HEADER_STRUCT.pack(
        FRAME_MAGIC,
        seq & 0xFFFFFFFF,
        ts_ms,
        frame.width,
        frame.height,
        frame.quality,
    )
    return header + frame.jpeg_bytes


@dataclass(frozen=True)
class QualityProfile:
    max_width: int
    max_height: int
    fps: int
    quality: int


QUALITY_PROFILES: tuple[QualityProfile, ...] = (
    QualityProfile(max_width=854, max_height=480, fps=10, quality=55),
    QualityProfile(max_width=1024, max_height=576, fps=12, quality=68),
    QualityProfile(max_width=1280, max_height=720, fps=15, quality=76),
    QualityProfile(max_width=1920, max_height=1080, fps=18, quality=88),
)


class AdaptiveBitrateController:
    """Adjusts resolution, FPS, and JPEG quality based on encode time and client acks."""

    def __init__(self, initial_level: int = 3) -> None:
        self._level = max(0, min(len(QUALITY_PROFILES) - 1, initial_level))
        self._good_streak = 0
        self._last_adjust = 0.0

    @property
    def profile(self) -> QualityProfile:
        return QUALITY_PROFILES[self._level]

    @property
    def level(self) -> int:
        return self._level

    def record_sample(self, in_flight: int, encode_ms: float, decode_ms: float = 0.0) -> None:
        now = time.monotonic()
        if in_flight >= 3 or encode_ms > 110.0 or decode_ms > 110.0:
            self._good_streak = 0
            if self._level > 0 and (now - self._last_adjust) >= 1.0:
                self._level -= 1
                self._last_adjust = now
        elif in_flight <= 1 and encode_ms < 45.0 and decode_ms < 45.0:
            self._good_streak += 1
            if self._good_streak >= 30 and self._level < len(QUALITY_PROFILES) - 1 and (now - self._last_adjust) >= 4.0:
                self._level += 1
                self._good_streak = 0
                self._last_adjust = now
        else:
            self._good_streak = 0


@dataclass
class StreamSession:
    """Tracks one user-approved screen-sharing session."""

    stream_id: str
    device_id: str
    device_name: str
    ws_session_id: str
    status: str  # 'pending_approval', 'approved', 'rejected', 'streaming', 'stopped', 'expired'
    created_at: str
    expires_at: str
    resolution: str = "1280x720"
    fps: float = 0.0
    frames_sent: int = 0
    frames_dropped: int = 0
    stop_event: threading.Event = field(default_factory=threading.Event)
    websocket: Optional[WebSocket] = None
    loop: Optional[asyncio.AbstractEventLoop] = None


class StreamManagerError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class ScreenStreamManager:
    """Manages stream approval, single active desktop stream, and cleanup."""

    def __init__(
        self,
        event_repo: ConnectionEventRepository,
        capture_service: Optional[ScreenCaptureService] = None,
        approval_ttl_seconds: int = 45,
    ) -> None:
        self.event_repo = event_repo
        self.capture = capture_service or ScreenCaptureService()
        self.approval_ttl_seconds = approval_ttl_seconds
        self._lock = threading.Lock()
        self._sessions: dict[str, StreamSession] = {}

    def request_stream(self, device_id: str, device_name: str, ws_session_id: str) -> StreamSession:
        """Create a pending screen-sharing request awaiting explicit Windows approval."""
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=self.approval_ttl_seconds)
        with self._lock:
            # Stop any prior active/pending streams for this device
            for existing in list(self._sessions.values()):
                if existing.device_id == device_id and existing.status in ("pending_approval", "approved", "streaming"):
                    existing.status = "stopped"
                    existing.stop_event.set()
                    self._schedule_ws_close(existing)

            stream_id = str(uuid.uuid4())
            sess = StreamSession(
                stream_id=stream_id,
                device_id=device_id,
                device_name=device_name,
                ws_session_id=ws_session_id,
                status="pending_approval",
                created_at=now.isoformat(),
                expires_at=expires.isoformat(),
            )
            self._sessions[stream_id] = sess

        self.event_repo.log(
            "stream.requested",
            True,
            device_id=device_id,
            session_id=ws_session_id,
            detail=f"Screen-sharing requested by '{device_name}'",
        )
        return sess

    def list_pending_approvals(self) -> list[StreamSession]:
        now = datetime.now(timezone.utc)
        with self._lock:
            pending: list[StreamSession] = []
            for sess in self._sessions.values():
                if sess.status == "pending_approval":
                    if datetime.fromisoformat(sess.expires_at) <= now:
                        sess.status = "expired"
                    else:
                        pending.append(sess)
            return pending

    def approve_stream(self, stream_id: str) -> StreamSession:
        with self._lock:
            sess = self._sessions.get(stream_id)
            if sess is None:
                raise StreamManagerError("STREAM_NOT_FOUND", "Stream request not found", 404)
            if sess.status != "pending_approval":
                raise StreamManagerError("INVALID_STATE", f"Stream is already {sess.status}", 409)
            sess.status = "approved"
        self.event_repo.log(
            "stream.approved",
            True,
            device_id=sess.device_id,
            session_id=sess.ws_session_id,
            detail=f"Screen-sharing approved for '{sess.device_name}'",
        )
        return sess

    def reject_stream(self, stream_id: str) -> StreamSession:
        with self._lock:
            sess = self._sessions.get(stream_id)
            if sess is None:
                raise StreamManagerError("STREAM_NOT_FOUND", "Stream request not found", 404)
            if sess.status in ("pending_approval", "approved"):
                sess.status = "rejected"
                sess.stop_event.set()
        self.event_repo.log(
            "stream.rejected",
            True,
            device_id=sess.device_id,
            session_id=sess.ws_session_id,
            detail=f"Screen-sharing rejected for '{sess.device_name}'",
        )
        return sess

    def get_session(self, stream_id: str) -> StreamSession:
        with self._lock:
            sess = self._sessions.get(stream_id)
            if sess is None:
                raise StreamManagerError("STREAM_NOT_FOUND", "Stream session not found", 404)
            if sess.status == "pending_approval" and datetime.fromisoformat(sess.expires_at) <= datetime.now(timezone.utc):
                sess.status = "expired"
            return sess

    def active_stream(self) -> Optional[StreamSession]:
        with self._lock:
            for sess in self._sessions.values():
                if sess.status in ("approved", "streaming"):
                    return sess
            return None

    def stop_stream(self, stream_id: str, reason: str = "Stopped") -> Optional[StreamSession]:
        with self._lock:
            sess = self._sessions.get(stream_id)
            if sess is None:
                return None
            if sess.status not in ("stopped", "rejected", "expired"):
                sess.status = "stopped"
            sess.stop_event.set()
            self._schedule_ws_close(sess)
        self.capture.stop()
        self.event_repo.log(
            "stream.stopped",
            True,
            device_id=sess.device_id,
            session_id=sess.ws_session_id,
            detail=reason,
        )
        return sess

    def stop_for_device(self, device_id: str, reason: str = "Device revoked or disconnected") -> None:
        with self._lock:
            targets = [
                s for s in self._sessions.values()
                if s.device_id == device_id and s.status in ("pending_approval", "approved", "streaming")
            ]
        for s in targets:
            self.stop_stream(s.stream_id, reason=reason)

    def stop_for_ws_session(self, ws_session_id: str, reason: str = "Session closed") -> None:
        with self._lock:
            targets = [
                s for s in self._sessions.values()
                if s.ws_session_id == ws_session_id and s.status in ("pending_approval", "approved", "streaming")
            ]
        for s in targets:
            self.stop_stream(s.stream_id, reason=reason)

    def stop_all(self, reason: str = "Agent stopped") -> None:
        with self._lock:
            targets = [
                s for s in self._sessions.values()
                if s.status in ("pending_approval", "approved", "streaming")
            ]
        for s in targets:
            self.stop_stream(s.stream_id, reason=reason)

    @staticmethod
    def _schedule_ws_close(sess: StreamSession) -> None:
        ws, loop = sess.websocket, sess.loop
        if ws is not None and loop is not None:
            try:
                asyncio.run_coroutine_threadsafe(ws.close(code=1000, reason="Stream stopped"), loop)
            except Exception:
                pass

    async def stream_over_websocket(self, stream_id: str, websocket: WebSocket) -> None:
        """Stream adaptive binary frames over an authenticated WebSocket until stopped."""
        sess = self.get_session(stream_id)
        if sess.status != "approved":
            await websocket.close(code=4003, reason=f"Stream status is {sess.status}")
            return

        loop = asyncio.get_running_loop()
        with self._lock:
            sess.status = "streaming"
            sess.websocket = websocket
            sess.loop = loop
            sess.stop_event.clear()

        self.capture.start()
        controller = AdaptiveBitrateController()
        ack_state = {"ack_seq": 0, "decode_ms": 0.0}

        async def _recv_acks() -> None:
            try:
                while not sess.stop_event.is_set():
                    msg = await websocket.receive_json()
                    if isinstance(msg, dict):
                        if msg.get("action") == "stop":
                            sess.stop_event.set()
                            break
                        if "ack_seq" in msg:
                            ack_state["ack_seq"] = int(msg["ack_seq"])
                            ack_state["decode_ms"] = float(msg.get("decode_ms", 0.0))
            except Exception:
                sess.stop_event.set()

        recv_task = asyncio.create_task(_recv_acks())
        seq = 0
        fps_window_start = time.monotonic()
        fps_window_frames = 0

        try:
            while not sess.stop_event.is_set():
                profile = controller.profile
                frame_interval = 1.0 / max(1, profile.fps)
                t0 = time.monotonic()

                in_flight = seq - ack_state["ack_seq"]
                if in_flight > 4:
                    # Apply backpressure: drop frame instead of queuing stale frames
                    sess.frames_dropped += 1
                    controller.record_sample(in_flight, 0.0, ack_state["decode_ms"])
                    await asyncio.sleep(0.03)
                    continue

                try:
                    frame = await asyncio.to_thread(
                        self.capture.capture_encoded_frame,
                        profile.max_width,
                        profile.max_height,
                        profile.quality,
                    )
                except ScreenCaptureError as exc:
                    await websocket.send_json({"error": {"code": "CAPTURE_FAILED", "message": str(exc)}})
                    break

                encode_ms = (time.monotonic() - t0) * 1000.0
                seq += 1
                ts_ms = int(time.time() * 1000)
                packet = pack_binary_frame(seq, ts_ms, frame)
                await websocket.send_bytes(packet)

                sess.frames_sent = seq
                sess.resolution = f"{frame.width}x{frame.height}"
                fps_window_frames += 1
                elapsed_win = time.monotonic() - fps_window_start
                if elapsed_win >= 1.0:
                    sess.fps = round(fps_window_frames / elapsed_win, 1)
                    fps_window_start = time.monotonic()
                    fps_window_frames = 0

                controller.record_sample(seq - ack_state["ack_seq"], encode_ms, ack_state["decode_ms"])
                sleep_for = frame_interval - (time.monotonic() - t0)
                if sleep_for > 0:
                    await asyncio.sleep(sleep_for)
        except Exception as exc:
            logger.exception("Screen stream loop ended with error: %r", exc)
        finally:
            sess.stop_event.set()
            recv_task.cancel()
            with self._lock:
                sess.websocket = None
                sess.loop = None
                if sess.status == "streaming":
                    sess.status = "stopped"
            self.capture.stop()
            try:
                await websocket.close(code=1000, reason="Stream ended")
            except Exception:
                pass
