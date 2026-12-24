"""Chunked file upload/download transfer manager with SHA-256 verification and cancellation."""

from __future__ import annotations

import hashlib
import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from agent.config import default_data_dir
from agent.database.repositories import Database
from agent.file_manager.file_access_policy import (
    FileAccessPolicy,
    FileSecurityError,
    validate_single_name,
)
from agent.file_manager.file_models import FileTransferSession

MAX_UPLOAD_SIZE_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB safety cap
MAX_ACTIVE_TRANSFERS_PER_DEVICE = 4
DOWNLOAD_CHUNK_SIZE = 256 * 1024  # 256 KB


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


class FileTransferManager:
    """Manages resumable chunked downloads and staged uploads with DB persistence."""

    def __init__(self, db: Database, staging_dir: Optional[Path] = None) -> None:
        self._db = db
        self._staging_dir = staging_dir or (default_data_dir() / "file_transfers_tmp")
        self._staging_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._cancelled: set[str] = set()

    def _row_to_session(self, row) -> FileTransferSession:
        return FileTransferSession(
            transfer_id=row["transfer_id"],
            device_id=row["device_id"],
            direction=row["direction"],
            root_id=row["root_id"],
            rel_path=row["rel_path"],
            file_name=row["file_name"],
            total_bytes=int(row["total_bytes"]),
            transferred_bytes=int(row["transferred_bytes"]),
            sha256=row["sha256"],
            status=row["status"],
            error_message=row["error_message"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
        )

    def _active_count_for_device(self, device_id: str) -> int:
        row = self._db.query_one(
            """
            SELECT COUNT(*) AS cnt FROM file_transfer_sessions
            WHERE device_id = ? AND status IN ('pending', 'active')
            """,
            (device_id,),
        )
        return int(row["cnt"]) if row else 0

    def init_download(
        self,
        device_id: str,
        root_id: str,
        root_path: str,
        rel_path: str,
    ) -> FileTransferSession:
        with self._lock:
            if self._active_count_for_device(device_id) >= MAX_ACTIVE_TRANSFERS_PER_DEVICE:
                raise FileSecurityError("Too many active transfers for this device")

            target, norm_rel = FileAccessPolicy.resolve_path(
                root_path, rel_path, must_exist=True, allow_root=False
            )
            if not target.is_file():
                raise FileSecurityError("Download target must be a file")

            size_bytes = int(target.stat().st_size)
            digest = _sha256_file(target)
            now = _utc_now()
            transfer_id = uuid.uuid4().hex

            self._db.execute(
                """
                INSERT INTO file_transfer_sessions (
                    transfer_id, device_id, direction, root_id, rel_path, file_name,
                    total_bytes, transferred_bytes, sha256, status, error_message,
                    created_at, updated_at, completed_at
                ) VALUES (?, ?, 'download', ?, ?, ?, ?, 0, ?, 'active', '', ?, ?, '')
                """,
                (transfer_id, device_id, root_id, norm_rel, target.name, size_bytes, digest, now, now),
            )
            return self.get_transfer(transfer_id)  # type: ignore[return-value]

    def init_upload(
        self,
        device_id: str,
        root_id: str,
        root_path: str,
        parent_rel_path: str,
        file_name: str,
        total_bytes: int,
        sha256: str = "",
        overwrite: bool = False,
    ) -> FileTransferSession:
        with self._lock:
            if total_bytes < 0 or total_bytes > MAX_UPLOAD_SIZE_BYTES:
                raise FileSecurityError("Upload file size exceeds permitted limit")
            if self._active_count_for_device(device_id) >= MAX_ACTIVE_TRANSFERS_PER_DEVICE:
                raise FileSecurityError("Too many active transfers for this device")

            clean_name = validate_single_name(file_name)
            parent_dir, norm_parent = FileAccessPolicy.resolve_path(
                root_path, parent_rel_path, must_exist=True, allow_root=True
            )
            if not parent_dir.is_dir():
                raise FileSecurityError("Upload destination parent is not a directory")

            target_rel = f"{norm_parent}/{clean_name}" if norm_parent else clean_name
            dest_path, _ = FileAccessPolicy.resolve_path(
                root_path, target_rel, must_exist=False, allow_root=False
            )
            if dest_path.exists() and not overwrite:
                raise FileSecurityError(f"File '{clean_name}' already exists")
            if dest_path.exists() and dest_path.is_dir():
                raise FileSecurityError("Cannot overwrite a directory with an uploaded file")

            transfer_id = uuid.uuid4().hex
            now = _utc_now()
            part_file = self._staging_dir / f"{transfer_id}.part"
            part_file.write_bytes(b"")

            self._db.execute(
                """
                INSERT INTO file_transfer_sessions (
                    transfer_id, device_id, direction, root_id, rel_path, file_name,
                    total_bytes, transferred_bytes, sha256, status, error_message,
                    created_at, updated_at, completed_at
                ) VALUES (?, ?, 'upload', ?, ?, ?, ?, 0, ?, 'active', '', ?, ?, '')
                """,
                (transfer_id, device_id, root_id, target_rel, clean_name, total_bytes, sha256.lower(), now, now),
            )
            return self.get_transfer(transfer_id)  # type: ignore[return-value]

    def write_upload_chunk(
        self,
        transfer_id: str,
        device_id: str,
        offset: int,
        data: bytes,
    ) -> FileTransferSession:
        with self._lock:
            session = self.get_transfer(transfer_id)
            if session is None or session.device_id != device_id:
                raise FileSecurityError("Transfer session not found")
            if session.direction != "upload":
                raise FileSecurityError("Invalid transfer direction")
            if session.status in ("cancelled", "failed", "completed") or transfer_id in self._cancelled:
                raise FileSecurityError(f"Transfer is {session.status}")
            if offset < 0 or offset + len(data) > session.total_bytes:
                raise FileSecurityError("Chunk offset/length out of bounds")

            part_file = self._staging_dir / f"{transfer_id}.part"
            if not part_file.exists():
                raise FileSecurityError("Upload staging file missing")

            with part_file.open("r+b") as f:
                f.seek(offset)
                f.write(data)

            new_transferred = max(session.transferred_bytes, offset + len(data))
            self._db.execute(
                """
                UPDATE file_transfer_sessions
                SET transferred_bytes = ?, updated_at = ?
                WHERE transfer_id = ?
                """,
                (new_transferred, _utc_now(), transfer_id),
            )
            return self.get_transfer(transfer_id)  # type: ignore[return-value]

    def complete_upload(
        self,
        transfer_id: str,
        device_id: str,
        root_path: str,
        overwrite: bool = False,
    ) -> FileTransferSession:
        with self._lock:
            session = self.get_transfer(transfer_id)
            if session is None or session.device_id != device_id:
                raise FileSecurityError("Transfer session not found")
            if session.direction != "upload":
                raise FileSecurityError("Invalid transfer direction")
            if session.status == "cancelled" or transfer_id in self._cancelled:
                raise FileSecurityError("Transfer was cancelled")

            part_file = self._staging_dir / f"{transfer_id}.part"
            if not part_file.exists():
                raise FileSecurityError("Upload staging file missing")

            actual_size = int(part_file.stat().st_size)
            if actual_size != session.total_bytes:
                self._mark_failed(transfer_id, f"Size mismatch: expected {session.total_bytes}, got {actual_size}")
                raise FileSecurityError("Uploaded file size does not match expected total_bytes")

            actual_sha = _sha256_file(part_file)
            if session.sha256 and actual_sha != session.sha256.lower():
                self._mark_failed(transfer_id, "SHA-256 checksum mismatch")
                part_file.unlink(missing_ok=True)
                raise FileSecurityError("Uploaded file SHA-256 checksum mismatch")

            dest_path, _ = FileAccessPolicy.resolve_path(
                root_path, session.rel_path, must_exist=False, allow_root=False
            )
            if dest_path.exists() and not overwrite:
                self._mark_failed(transfer_id, "Destination file already exists")
                part_file.unlink(missing_ok=True)
                raise FileSecurityError("Destination file already exists")

            try:
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                if dest_path.exists() and overwrite:
                    dest_path.unlink()
                shutil.move(str(part_file), str(dest_path))
            except OSError as exc:
                self._mark_failed(transfer_id, str(exc))
                raise FileSecurityError(f"Failed to finalize upload: {exc}") from exc

            now = _utc_now()
            self._db.execute(
                """
                UPDATE file_transfer_sessions
                SET status = 'completed', transferred_bytes = ?, sha256 = ?,
                    updated_at = ?, completed_at = ?
                WHERE transfer_id = ?
                """,
                (actual_size, actual_sha, now, now, transfer_id),
            )
            return self.get_transfer(transfer_id)  # type: ignore[return-value]

    def update_download_progress(self, transfer_id: str, transferred_bytes: int, completed: bool = False) -> None:
        now = _utc_now()
        if completed:
            self._db.execute(
                """
                UPDATE file_transfer_sessions
                SET transferred_bytes = ?, status = 'completed', updated_at = ?, completed_at = ?
                WHERE transfer_id = ? AND status != 'cancelled'
                """,
                (transferred_bytes, now, now, transfer_id),
            )
        else:
            self._db.execute(
                """
                UPDATE file_transfer_sessions
                SET transferred_bytes = ?, updated_at = ?
                WHERE transfer_id = ? AND status = 'active'
                """,
                (transferred_bytes, now, transfer_id),
            )

    def _mark_failed(self, transfer_id: str, error_message: str) -> None:
        self._db.execute(
            """
            UPDATE file_transfer_sessions
            SET status = 'failed', error_message = ?, updated_at = ?
            WHERE transfer_id = ?
            """,
            (error_message[:500], _utc_now(), transfer_id),
        )

    def cancel_transfer(self, transfer_id: str, device_id: Optional[str] = None) -> Optional[FileTransferSession]:
        with self._lock:
            session = self.get_transfer(transfer_id)
            if session is None:
                return None
            if device_id is not None and session.device_id != device_id:
                raise FileSecurityError("Transfer belongs to another device")
            self._cancelled.add(transfer_id)
            if session.direction == "upload":
                part_file = self._staging_dir / f"{transfer_id}.part"
                part_file.unlink(missing_ok=True)
            if session.status in ("pending", "active"):
                self._db.execute(
                    """
                    UPDATE file_transfer_sessions
                    SET status = 'cancelled', updated_at = ?
                    WHERE transfer_id = ?
                    """,
                    (_utc_now(), transfer_id),
                )
            return self.get_transfer(transfer_id)

    def cancel_device_transfers(self, device_id: str) -> int:
        rows = self._db.query_all(
            "SELECT transfer_id FROM file_transfer_sessions WHERE device_id = ? AND status IN ('pending', 'active')",
            (device_id,),
        )
        count = 0
        for row in rows:
            if self.cancel_transfer(row["transfer_id"]):
                count += 1
        return count

    def get_transfer(self, transfer_id: str) -> Optional[FileTransferSession]:
        row = self._db.query_one(
            "SELECT * FROM file_transfer_sessions WHERE transfer_id = ?",
            (transfer_id,),
        )
        return self._row_to_session(row) if row else None

    def list_transfers(self, limit: int = 50) -> list[FileTransferSession]:
        rows = self._db.query_all(
            "SELECT * FROM file_transfer_sessions ORDER BY updated_at DESC LIMIT ?",
            (max(1, min(limit, 200)),),
        )
        return [self._row_to_session(r) for r in rows]

    def is_cancelled(self, transfer_id: str) -> bool:
        return transfer_id in self._cancelled
