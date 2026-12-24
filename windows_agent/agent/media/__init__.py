"""Phase 6 Screenshot and Screen Recording Sharing package (lazy exports for cross-platform safety)."""

from __future__ import annotations

from typing import Any

__all__ = ["MediaService", "MediaStorageError", "MediaUnsupportedError"]


def __getattr__(name: str) -> Any:
    if name == "MediaService":
        from agent.media.media_service import MediaService

        return MediaService
    if name in ("MediaStorageError", "MediaUnsupportedError"):
        from agent.media import media_storage

        return getattr(media_storage, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
