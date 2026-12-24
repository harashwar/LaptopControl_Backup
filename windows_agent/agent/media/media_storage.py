"""Dedicated local media storage manager with path-traversal protection and temp cleanup."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from agent.config import default_data_dir

DEFAULT_STORAGE_LIMIT_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB


class MediaStorageError(Exception):
    """Raised when media storage validation or file access fails."""


class MediaUnsupportedError(MediaStorageError):
    """Raised when Windows-only media capture/recording is invoked on a non-Windows host."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


class MediaStorage:
    """Manages %LOCALAPPDATA%/LaptopControl/media/{screenshots,recordings,temporary}."""

    def __init__(
        self,
        base_dir: Path | None = None,
        storage_limit_bytes: int = DEFAULT_STORAGE_LIMIT_BYTES,
    ) -> None:
        self.base_dir = (base_dir or (default_data_dir() / "media")).resolve()
        self.screenshots_dir = self.base_dir / "screenshots"
        self.recordings_dir = self.base_dir / "recordings"
        self.temporary_dir = self.base_dir / "temporary"
        self.storage_limit_bytes = max(1024 * 1024, storage_limit_bytes)

        for d in (self.base_dir, self.screenshots_dir, self.recordings_dir, self.temporary_dir):
            d.mkdir(parents=True, exist_ok=True)

    def resolve_relative_path(self, relative_path: str) -> Path:
        raw = relative_path.strip().replace("\\", "/")
        if not raw or raw.startswith("/") or ".." in Path(raw).parts:
            raise MediaStorageError("Invalid relative media path")
        target = Path(os.path.realpath(self.base_dir / raw))
        base_real = Path(os.path.realpath(self.base_dir))
        try:
            if os.path.commonpath([str(base_real), str(target)]) != str(base_real):
                raise MediaStorageError("Media path escapes storage root")
        except ValueError as exc:
            raise MediaStorageError("Invalid media path") from exc
        if target == base_real:
            raise MediaStorageError("Media path cannot be root directory")
        return target

    def cleanup_temporary(self) -> int:
        removed = 0
        if not self.temporary_dir.exists():
            return 0
        for p in self.temporary_dir.iterdir():
            try:
                if p.is_file():
                    p.unlink()
                    removed += 1
            except OSError:
                continue
        return removed

    def storage_usage(self) -> tuple[int, int, bool]:
        used = 0
        for folder in (self.screenshots_dir, self.recordings_dir):
            if not folder.exists():
                continue
            for p in folder.rglob("*"):
                if p.is_file():
                    try:
                        used += p.stat().st_size
                    except OSError:
                        pass
        warning = used >= int(self.storage_limit_bytes * 0.8)
        return used, self.storage_limit_bytes, warning
