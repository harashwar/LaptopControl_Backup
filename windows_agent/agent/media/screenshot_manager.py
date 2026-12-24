"""Windows primary-monitor screenshot capture manager with secure-desktop guard."""

from __future__ import annotations

import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional

from PIL import Image, ImageGrab

from agent.input.keyboard_controller import Win32KeyboardDriver
from agent.media.media_storage import (
    MediaStorage,
    MediaStorageError,
    MediaUnsupportedError,
    sha256_file,
)


@dataclass(frozen=True)
class CapturedScreenshot:
    media_id: str
    filename: str
    relative_path: str
    mime_type: str
    file_size: int
    width: int
    height: int
    sha256: str
    monitor_info: str
    created_at: str


class ScreenshotManager:
    """Captures PNG or JPEG screenshots of the primary monitor into MediaStorage."""

    def __init__(
        self,
        storage: MediaStorage,
        grab_fn: Optional[Callable[[], Image.Image]] = None,
        secure_desktop_fn: Optional[Callable[[], bool]] = None,
    ) -> None:
        self._storage = storage
        self._has_custom_grab = grab_fn is not None
        self._grab_fn = grab_fn or (lambda: ImageGrab.grab(all_screens=False))
        self._secure_desktop_fn = secure_desktop_fn or Win32KeyboardDriver().is_secure_desktop

    def capture(self, *, fmt: str = "jpeg", quality: int = 88) -> CapturedScreenshot:
        if sys.platform != "win32" and not self._has_custom_grab:
            raise MediaUnsupportedError("Windows screenshot capture is not supported on this platform")
        if self._secure_desktop_fn():
            raise MediaStorageError("Cannot capture Windows secure/UAC desktop")

        fmt_norm = fmt.lower().strip()
        if fmt_norm not in ("png", "jpeg"):
            raise MediaStorageError("Unsupported screenshot format")

        try:
            img = self._grab_fn()
        except Exception as exc:
            raise MediaStorageError(f"Screenshot capture failed: {exc}") from exc

        media_id = str(uuid.uuid4())
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        ext = "png" if fmt_norm == "png" else "jpg"
        mime = "image/png" if fmt_norm == "png" else "image/jpeg"
        filename = f"screenshot_{stamp}_{media_id[:8]}.{ext}"
        rel_path = f"screenshots/{filename}"
        dest = self._storage.resolve_relative_path(rel_path)

        try:
            width, height = img.size
            if width <= 0 or height <= 0:
                raise MediaStorageError("Captured image has invalid dimensions")
            if fmt_norm == "jpeg" and img.mode != "RGB":
                img = img.convert("RGB")
            if fmt_norm == "png":
                img.save(dest, format="PNG", optimize=True)
            else:
                img.save(dest, format="JPEG", quality=max(20, min(95, quality)), optimize=True)
        except MediaStorageError:
            raise
        except Exception as exc:
            raise MediaStorageError(f"Failed saving screenshot: {exc}") from exc
        finally:
            try:
                img.close()
            except Exception:
                pass

        return CapturedScreenshot(
            media_id=media_id,
            filename=filename,
            relative_path=rel_path,
            mime_type=mime,
            file_size=dest.stat().st_size,
            width=width,
            height=height,
            sha256=sha256_file(dest),
            monitor_info=f"Primary ({width}x{height})",
            created_at=datetime.now(timezone.utc).isoformat(),
        )
