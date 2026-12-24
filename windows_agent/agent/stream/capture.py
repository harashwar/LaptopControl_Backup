"""Primary Windows desktop screen capture using Pillow ImageGrab with safe resource handling."""

from __future__ import annotations

import ctypes
import io
import os
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageGrab


@dataclass(frozen=True)
class CapturedFrame:
    """Encoded screen frame with dimensions and quality metadata."""

    jpeg_bytes: bytes
    width: int
    height: int
    source_width: int
    source_height: int
    quality: int


class ScreenCaptureError(Exception):
    """Raised when desktop screen capture fails."""


class ScreenCaptureService:
    """Captures the primary Windows desktop and encodes aspect-preserving JPEG frames."""

    def __init__(
        self,
        grab_fn: Optional[Callable[[], Image.Image]] = None,
    ) -> None:
        self._grab_fn = grab_fn or (lambda: ImageGrab.grab(all_screens=False))
        self._active = False

    @property
    def is_active(self) -> bool:
        return self._active

    def start(self) -> None:
        self._active = True

    def stop(self) -> None:
        self._active = False

    def capture_encoded_frame(
        self,
        max_width: int = 1280,
        max_height: int = 720,
        quality: int = 70,
    ) -> CapturedFrame:
        """Capture the primary desktop, scale preserving aspect ratio, and JPEG-encode."""
        if not self._active:
            raise ScreenCaptureError("Screen capture service is not active")

        try:
            img = self._grab_fn()
        except Exception as exc:
            raise ScreenCaptureError(f"Desktop capture failed: {exc}") from exc

        try:
            src_w, src_h = img.size
            if src_w <= 0 or src_h <= 0:
                raise ScreenCaptureError("Captured frame has invalid dimensions")

            if img.mode != "RGB":
                img = img.convert("RGB")

            # Preserve aspect ratio while fitting within max_width x max_height
            scale = min(max_width / src_w, max_height / src_h, 1.0)
            out_w = max(1, int(src_w * scale))
            out_h = max(1, int(src_h * scale))
            if out_w != src_w or out_h != src_h:
                img = img.resize((out_w, out_h), Image.Resampling.BICUBIC)

            if os.name == "nt":
                self._draw_cursor_overlay(img, src_w, src_h, out_w, out_h)

            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=max(20, min(95, quality)), optimize=False)
            return CapturedFrame(
                jpeg_bytes=buf.getvalue(),
                width=out_w,
                height=out_h,
                source_width=src_w,
                source_height=src_h,
                quality=quality,
            )
        except ScreenCaptureError:
            raise
        except Exception as exc:
            raise ScreenCaptureError(f"Frame encoding failed: {exc}") from exc
        finally:
            try:
                img.close()
            except Exception:
                pass

    @staticmethod
    def _draw_cursor_overlay(
        img: Image.Image,
        src_w: int,
        src_h: int,
        out_w: int,
        out_h: int,
    ) -> None:
        """Draw a crisp cursor arrow at the current Windows pointer position."""
        try:
            pt = wintypes.POINT()
            if not ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                return
            cx = int(round((pt.x / max(1, src_w)) * out_w))
            cy = int(round((pt.y / max(1, src_h)) * out_h))
            if cx < 0 or cy < 0 or cx >= out_w or cy >= out_h:
                return
            draw = ImageDraw.Draw(img)
            arrow = [
                (cx, cy),
                (cx, cy + 16),
                (cx + 4, cy + 12),
                (cx + 8, cy + 19),
                (cx + 11, cy + 17),
                (cx + 7, cy + 11),
                (cx + 12, cy + 11),
            ]
            draw.polygon(arrow, fill=(255, 255, 255), outline=(15, 23, 42))
        except Exception:
            pass
