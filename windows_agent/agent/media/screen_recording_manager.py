"""Windows MP4/H.264 screen recording manager using PyAV with explicit approval and temp safety."""

from __future__ import annotations

import os
import shutil
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Callable, Optional

from PIL import Image, ImageGrab

from agent.input.keyboard_controller import Win32KeyboardDriver
from agent.logging_setup import get_logger
from agent.media.media_storage import (
    MediaStorage,
    MediaStorageError,
    MediaUnsupportedError,
    sha256_file,
)

logger = get_logger("media.recording")


@dataclass
class RecordingSession:
    recording_id: str
    media_id: str
    device_id: str
    device_name: str
    fps: int
    max_width: int
    max_height: int
    status: str  # 'pending_approval', 'approved', 'rejected', 'recording', 'finalizing', 'ready', 'failed'
    filename: str
    relative_path: str
    temp_path: Path
    final_path: Path
    width: int = 0
    height: int = 0
    duration_seconds: float = 0.0
    file_size: int = 0
    sha256: str = ""
    created_at: str = ""
    started_monotonic: float = 0.0
    error_message: Optional[str] = None
    stop_event: threading.Event = field(default_factory=threading.Event)
    thread: Optional[threading.Thread] = None


class ScreenRecordingManager:
    """Supervises approval-gated desktop MP4 (H.264) recording and resource cleanup."""

    def __init__(
        self,
        storage: MediaStorage,
        grab_fn: Optional[Callable[[], Image.Image]] = None,
        secure_desktop_fn: Optional[Callable[[], bool]] = None,
        on_recording_finished: Optional[Callable[[RecordingSession], None]] = None,
    ) -> None:
        self._storage = storage
        self._grab_fn = grab_fn or (lambda: ImageGrab.grab(all_screens=False))
        self._secure_desktop_fn = secure_desktop_fn or Win32KeyboardDriver().is_secure_desktop
        self._on_finished = on_recording_finished
        self._lock = threading.Lock()
        self._current: Optional[RecordingSession] = None

    def current_session(self) -> Optional[RecordingSession]:
        with self._lock:
            if self._current and self._current.status == "recording":
                self._current.duration_seconds = max(
                    0.0, time.monotonic() - self._current.started_monotonic
                )
            return self._current

    def request_recording(
        self,
        *,
        device_id: str,
        device_name: str,
        fps: int = 15,
        max_width: int = 1920,
        max_height: int = 1080,
    ) -> RecordingSession:
        with self._lock:
            if self._current and self._current.status in (
                "pending_approval",
                "approved",
                "recording",
                "finalizing",
            ):
                raise MediaStorageError("A recording session is already active or awaiting approval")

            rec_id = str(uuid.uuid4())
            media_id = str(uuid.uuid4())
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            filename = f"recording_{stamp}_{media_id[:8]}.mp4"
            rel_path = f"recordings/{filename}"
            final_path = self._storage.resolve_relative_path(rel_path)
            temp_path = self._storage.resolve_relative_path(f"temporary/{filename}.tmp.mp4")

            sess = RecordingSession(
                recording_id=rec_id,
                media_id=media_id,
                device_id=device_id,
                device_name=device_name,
                fps=fps,
                max_width=max_width,
                max_height=max_height,
                status="pending_approval",
                filename=filename,
                relative_path=rel_path,
                temp_path=temp_path,
                final_path=final_path,
                created_at=datetime.now(timezone.utc).isoformat(),
            )
            self._current = sess
            return sess

    def approve_recording(self, recording_id: str) -> RecordingSession:
        with self._lock:
            sess = self._current
            if sess is None or sess.recording_id != recording_id:
                raise KeyError("Recording request not found")
            if sess.status != "pending_approval":
                raise MediaStorageError(f"Recording is '{sess.status}', not awaiting approval")
            sess.status = "approved"
            return sess

    def reject_recording(self, recording_id: str, reason: str = "Rejected by Windows user") -> RecordingSession:
        with self._lock:
            sess = self._current
            if sess is None or sess.recording_id != recording_id:
                raise KeyError("Recording request not found")
            if sess.status != "pending_approval":
                raise MediaStorageError(f"Recording is '{sess.status}', not awaiting approval")
            sess.status = "rejected"
            sess.error_message = reason
            return sess

    def start_recording(self, recording_id: str, *, device_id: Optional[str] = None) -> RecordingSession:
        with self._lock:
            sess = self._current
            if sess is None or sess.recording_id != recording_id:
                raise KeyError("Recording session not found")
            if device_id is not None and sess.device_id != device_id:
                raise PermissionError("Recording session belongs to another device")
            if sess.status == "recording":
                return sess
            if sess.status != "approved":
                raise MediaStorageError(f"Recording requires Windows approval (status={sess.status})")

            sess.status = "recording"
            sess.started_monotonic = time.monotonic()
            sess.stop_event.clear()
            t = threading.Thread(target=self._record_loop, args=(sess,), daemon=True)
            sess.thread = t
            t.start()
            return sess

    def stop_recording(self, recording_id: Optional[str] = None, *, device_id: Optional[str] = None) -> Optional[RecordingSession]:
        thread_to_join: Optional[threading.Thread] = None
        with self._lock:
            sess = self._current
            if sess is None:
                return None
            if recording_id and sess.recording_id != recording_id:
                raise KeyError("Recording session not found")
            if device_id is not None and sess.device_id != device_id:
                raise PermissionError("Recording session belongs to another device")
            if sess.status in ("pending_approval", "approved"):
                sess.status = "rejected"
                sess.error_message = "Cancelled before recording started"
                return sess
            if sess.status == "recording":
                sess.status = "finalizing"
                sess.stop_event.set()
                thread_to_join = sess.thread

        if thread_to_join is not None and thread_to_join.is_alive():
            thread_to_join.join(timeout=10.0)
        return self._current

    def _compute_output_dims(self, src_w: int, src_h: int, max_w: int, max_h: int) -> tuple[int, int]:
        scale = min(max_w / src_w, max_h / src_h, 1.0)
        out_w = max(2, int(src_w * scale) & ~1)
        out_h = max(2, int(src_h * scale) & ~1)
        return out_w, out_h

    def _record_loop(self, sess: RecordingSession) -> None:
        container = None
        stream = None
        frame_idx = 0
        interval = 1.0 / max(1, sess.fps)
        try:
            try:
                import av  # type: ignore[import-not-found]
            except ImportError as exc:
                raise MediaUnsupportedError("PyAV screen recording is not available on this host") from exc

            first_img = self._grab_fn()
            try:
                src_w, src_h = first_img.size
                out_w, out_h = self._compute_output_dims(src_w, src_h, sess.max_width, sess.max_height)
                sess.width = out_w
                sess.height = out_h
            finally:
                first_img.close()

            container = av.open(
                str(sess.temp_path),
                mode="w",
                format="mp4",
                options={"movflags": "faststart"},
            )
            codec_name = "libx264" if "libx264" in av.codecs_available else "mpeg4"
            stream = container.add_stream(codec_name, rate=sess.fps)
            stream.width = out_w
            stream.height = out_h
            stream.pix_fmt = "yuv420p"
            if codec_name == "libx264":
                stream.options = {"preset": "ultrafast", "crf": "26", "tune": "zerolatency"}

            while not sess.stop_event.is_set():
                loop_start = time.monotonic()
                if self._secure_desktop_fn():
                    time.sleep(0.1)
                    continue

                img = self._grab_fn()
                try:
                    if img.mode != "RGB":
                        img = img.convert("RGB")
                    if img.size != (out_w, out_h):
                        img = img.resize((out_w, out_h), Image.Resampling.BILINEAR)
                    video_frame = av.VideoFrame.from_image(img)
                    video_frame.pts = frame_idx
                    video_frame.time_base = Fraction(1, sess.fps)
                    for packet in stream.encode(video_frame):
                        container.mux(packet)
                    frame_idx += 1
                    sess.duration_seconds = frame_idx / float(sess.fps)
                finally:
                    img.close()

                elapsed = time.monotonic() - loop_start
                sleep_for = interval - elapsed
                if sleep_for > 0:
                    sess.stop_event.wait(sleep_for)

            # Flush encoder
            for packet in stream.encode():
                container.mux(packet)
            container.close()
            container = None

            if not sess.temp_path.exists() or sess.temp_path.stat().st_size == 0:
                raise MediaStorageError("Recorded MP4 file is empty")

            shutil.move(str(sess.temp_path), str(sess.final_path))
            sess.file_size = sess.final_path.stat().st_size
            sess.sha256 = sha256_file(sess.final_path)
            sess.status = "ready"
        except Exception as exc:
            logger.exception("Screen recording failed: %s", exc)
            sess.status = "failed"
            sess.error_message = str(exc)
            if container is not None:
                try:
                    container.close()
                except Exception:
                    pass
            if sess.temp_path.exists():
                try:
                    sess.temp_path.unlink()
                except OSError:
                    pass
        finally:
            if self._on_finished is not None:
                try:
                    self._on_finished(sess)
                except Exception:
                    pass
