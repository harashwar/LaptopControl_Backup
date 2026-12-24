"""Coordinating service for Phase 7 File Manager (approved roots, browsing, ops, transfers, audit)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from agent.database.repositories import Database
from agent.file_manager.file_access_policy import FileAccessPolicy, FileSecurityError
from agent.file_manager.file_manager import FileManager
from agent.file_manager.file_models import (
    ApprovedDirectory,
    ApprovedDirectoryAdmin,
    FileListResponse,
    FileMetadataResponse,
    FileOperationEvent,
    FileOperationResponse,
    FileSearchResponse,
    FileTransferSession,
)
from agent.file_manager.file_operations import FileOperations
from agent.file_manager.file_transfer_manager import FileTransferManager


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class FileService:
    """High-level facade connecting SQLite approved roots, FileManager, FileOperations, and Transfers."""

    def __init__(self, db: Database, staging_dir: Optional[Path] = None) -> None:
        self._db = db
        self._transfers = FileTransferManager(db, staging_dir=staging_dir)

    @property
    def transfers(self) -> FileTransferManager:
        return self._transfers

    # ------------------------------------------------------------------
    # Approved Directory Management (Windows-only approval/revocation)
    # ------------------------------------------------------------------

    def add_approved_directory(self, raw_path: str, label: Optional[str] = None) -> ApprovedDirectoryAdmin:
        resolved = FileAccessPolicy.validate_new_root(raw_path)
        clean_label = (label or resolved.name or str(resolved)).strip()[:100]
        now = _utc_now()

        existing = self._db.query_one(
            "SELECT * FROM approved_directories WHERE root_path = ?",
            (str(resolved),),
        )
        if existing:
            self._db.execute(
                """
                UPDATE approved_directories
                SET label = ?, enabled = 1, updated_at = ?
                WHERE dir_id = ?
                """,
                (clean_label, now, existing["dir_id"]),
            )
            dir_id = existing["dir_id"]
        else:
            dir_id = uuid.uuid4().hex[:12]
            self._db.execute(
                """
                INSERT INTO approved_directories (dir_id, label, root_path, enabled, created_at, updated_at)
                VALUES (?, ?, ?, 1, ?, ?)
                """,
                (dir_id, clean_label, str(resolved), now, now),
            )

        self.record_event("windows_ui", "approve_root", dir_id, clean_label, "ok", "Directory approved")
        row = self._db.query_one("SELECT * FROM approved_directories WHERE dir_id = ?", (dir_id,))
        return self._row_to_admin_dir(row)

    def remove_approved_directory(self, dir_id: str) -> bool:
        row = self._db.query_one("SELECT * FROM approved_directories WHERE dir_id = ?", (dir_id,))
        if not row:
            return False
        self._db.execute("DELETE FROM approved_directories WHERE dir_id = ?", (dir_id,))
        self.record_event("windows_ui", "revoke_root", dir_id, row["label"], "ok", "Directory access revoked")
        return True

    def list_approved_directories_admin(self) -> list[ApprovedDirectoryAdmin]:
        rows = self._db.query_all("SELECT * FROM approved_directories ORDER BY label ASC")
        return [self._row_to_admin_dir(r) for r in rows]

    def list_approved_directories(self) -> list[ApprovedDirectory]:
        rows = self._db.query_all(
            "SELECT * FROM approved_directories WHERE enabled = 1 ORDER BY label ASC"
        )
        return [
            ApprovedDirectory(
                dir_id=r["dir_id"],
                label=r["label"],
                enabled=bool(r["enabled"]),
                created_at=r["created_at"],
                updated_at=r["updated_at"],
            )
            for r in rows
        ]

    def _require_root(self, root_id: str) -> ApprovedDirectoryAdmin:
        row = self._db.query_one(
            "SELECT * FROM approved_directories WHERE dir_id = ? AND enabled = 1",
            (root_id,),
        )
        if not row:
            raise FileSecurityError("Approved directory not found or access revoked")
        return self._row_to_admin_dir(row)

    @staticmethod
    def _row_to_admin_dir(row) -> ApprovedDirectoryAdmin:
        return ApprovedDirectoryAdmin(
            dir_id=row["dir_id"],
            label=row["label"],
            root_path=row["root_path"],
            enabled=bool(row["enabled"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    # ------------------------------------------------------------------
    # Browsing & Search
    # ------------------------------------------------------------------

    def list_directory(
        self,
        device_id: str,
        root_id: str,
        rel_path: str = "",
        *,
        sort_by: Literal["name", "size", "modified", "type"] = "name",
        descending: bool = False,
        include_hidden: bool = False,
        limit: int = 500,
        offset: int = 0,
    ) -> FileListResponse:
        root = self._require_root(root_id)
        try:
            res = FileManager.list_directory(
                root.dir_id,
                root.label,
                root.root_path,
                rel_path,
                sort_by=sort_by,
                descending=descending,
                include_hidden=include_hidden,
                limit=limit,
                offset=offset,
            )
            return res
        except FileSecurityError as exc:
            self.record_event(device_id, "list", root_id, rel_path, "denied", str(exc))
            raise

    def get_metadata(self, device_id: str, root_id: str, rel_path: str) -> FileMetadataResponse:
        root = self._require_root(root_id)
        try:
            return FileManager.get_metadata(root.dir_id, root.label, root.root_path, rel_path)
        except FileSecurityError as exc:
            self.record_event(device_id, "metadata", root_id, rel_path, "denied", str(exc))
            raise

    def search(
        self,
        device_id: str,
        root_id: str,
        query: str,
        rel_path: str = "",
        max_results: int = 100,
    ) -> FileSearchResponse:
        root = self._require_root(root_id)
        try:
            return FileManager.search(root.dir_id, root.root_path, query, rel_path, max_results=max_results)
        except FileSecurityError as exc:
            self.record_event(device_id, "search", root_id, rel_path, "denied", str(exc))
            raise

    # ------------------------------------------------------------------
    # Mutations
    # ------------------------------------------------------------------

    def create_folder(
        self, device_id: str, root_id: str, parent_rel_path: str, folder_name: str
    ) -> FileOperationResponse:
        root = self._require_root(root_id)
        try:
            res = FileOperations.create_folder(root.dir_id, root.root_path, parent_rel_path, folder_name)
            self.record_event(device_id, "create_folder", root_id, res.rel_path, "ok", res.message)
            return res
        except FileSecurityError as exc:
            self.record_event(device_id, "create_folder", root_id, f"{parent_rel_path}/{folder_name}", "denied", str(exc))
            raise

    def rename_item(self, device_id: str, root_id: str, rel_path: str, new_name: str) -> FileOperationResponse:
        root = self._require_root(root_id)
        try:
            res = FileOperations.rename_item(root.dir_id, root.root_path, rel_path, new_name)
            self.record_event(device_id, "rename", root_id, res.rel_path, "ok", res.message)
            return res
        except FileSecurityError as exc:
            self.record_event(device_id, "rename", root_id, rel_path, "denied", str(exc))
            raise

    def copy_or_move(
        self,
        device_id: str,
        operation: str,
        source_root_id: str,
        source_rel_path: str,
        dest_root_id: str,
        dest_parent_rel_path: str,
        overwrite: bool = False,
    ) -> FileOperationResponse:
        src_root = self._require_root(source_root_id)
        dest_root = self._require_root(dest_root_id)
        try:
            res = FileOperations.copy_or_move(
                operation=operation,
                source_root_id=src_root.dir_id,
                source_root_path=src_root.root_path,
                source_rel_path=source_rel_path,
                dest_root_id=dest_root.dir_id,
                dest_root_path=dest_root.root_path,
                dest_parent_rel_path=dest_parent_rel_path,
                overwrite=overwrite,
            )
            self.record_event(device_id, operation, dest_root_id, res.rel_path, "ok", res.message)
            return res
        except FileSecurityError as exc:
            self.record_event(device_id, operation, source_root_id, source_rel_path, "denied", str(exc))
            raise

    def delete_item(self, device_id: str, root_id: str, rel_path: str, confirm: bool) -> FileOperationResponse:
        root = self._require_root(root_id)
        try:
            res = FileOperations.delete_item(root.dir_id, root.root_path, rel_path, confirm=confirm)
            self.record_event(device_id, "delete", root_id, res.rel_path, "ok", res.message)
            return res
        except FileSecurityError as exc:
            self.record_event(device_id, "delete", root_id, rel_path, "denied", str(exc))
            raise

    # ------------------------------------------------------------------
    # Transfers
    # ------------------------------------------------------------------

    def init_download(self, device_id: str, root_id: str, rel_path: str) -> tuple[FileTransferSession, Path]:
        root = self._require_root(root_id)
        session = self._transfers.init_download(device_id, root.dir_id, root.root_path, rel_path)
        resolved, _ = FileAccessPolicy.resolve_path(root.root_path, session.rel_path, must_exist=True, allow_root=False)
        self.record_event(device_id, "download_init", root_id, session.rel_path, "ok", f"transfer={session.transfer_id}")
        return session, resolved

    def resolve_download_file(self, transfer_id: str, device_id: str) -> tuple[FileTransferSession, Path]:
        session = self._transfers.get_transfer(transfer_id)
        if session is None or session.device_id != device_id or session.direction != "download":
            raise FileSecurityError("Download transfer session not found")
        if session.status == "cancelled" or self._transfers.is_cancelled(transfer_id):
            raise FileSecurityError("Download transfer was cancelled")
        root = self._require_root(session.root_id)
        resolved, _ = FileAccessPolicy.resolve_path(root.root_path, session.rel_path, must_exist=True, allow_root=False)
        return session, resolved

    def init_upload(
        self,
        device_id: str,
        root_id: str,
        parent_rel_path: str,
        file_name: str,
        total_bytes: int,
        sha256: str = "",
        overwrite: bool = False,
    ) -> FileTransferSession:
        root = self._require_root(root_id)
        session = self._transfers.init_upload(
            device_id, root.dir_id, root.root_path, parent_rel_path, file_name, total_bytes, sha256, overwrite
        )
        self.record_event(device_id, "upload_init", root_id, session.rel_path, "ok", f"transfer={session.transfer_id}")
        return session

    def complete_upload(
        self, transfer_id: str, device_id: str, overwrite: bool = False
    ) -> FileTransferSession:
        session = self._transfers.get_transfer(transfer_id)
        if session is None or session.device_id != device_id:
            raise FileSecurityError("Transfer session not found")
        root = self._require_root(session.root_id)
        done = self._transfers.complete_upload(transfer_id, device_id, root.root_path, overwrite=overwrite)
        self.record_event(device_id, "upload_complete", root.dir_id, done.rel_path, "ok", f"bytes={done.total_bytes}")
        return done

    # ------------------------------------------------------------------
    # Audit Log
    # ------------------------------------------------------------------

    def record_event(
        self,
        device_id: str,
        operation: str,
        root_id: str,
        target_path: str,
        status: str,
        details: str = "",
    ) -> None:
        self._db.execute(
            """
            INSERT INTO file_operation_events (device_id, operation, root_id, target_path, status, details, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (device_id, operation, root_id, target_path[:500], status, details[:500], _utc_now()),
        )

    def list_events(self, limit: int = 100) -> list[FileOperationEvent]:
        rows = self._db.query_all(
            "SELECT * FROM file_operation_events ORDER BY id DESC LIMIT ?",
            (max(1, min(limit, 300)),),
        )
        return [
            FileOperationEvent(
                id=int(r["id"]),
                device_id=r["device_id"],
                operation=r["operation"],
                root_id=r["root_id"],
                target_path=r["target_path"],
                status=r["status"],
                details=r["details"],
                timestamp=r["timestamp"],
            )
            for r in rows
        ]
