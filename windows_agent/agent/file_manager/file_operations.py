"""Safe file and folder mutation operations (create folder, rename, copy, move, delete)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path, PurePosixPath

from agent.file_manager.file_access_policy import (
    FileAccessPolicy,
    FileSecurityError,
    validate_single_name,
)
from agent.file_manager.file_models import FileOperationResponse


class FileOperations:
    """Performs validated file operations strictly within approved root directories."""

    @staticmethod
    def create_folder(root_id: str, root_path: str, parent_rel_path: str, folder_name: str) -> FileOperationResponse:
        clean_name = validate_single_name(folder_name)
        parent_dir, norm_parent = FileAccessPolicy.resolve_path(
            root_path, parent_rel_path, must_exist=True, allow_root=True
        )
        if not parent_dir.is_dir():
            raise FileSecurityError("Parent path is not a directory")

        target_rel = f"{norm_parent}/{clean_name}" if norm_parent else clean_name
        target_path, _ = FileAccessPolicy.resolve_path(
            root_path, target_rel, must_exist=False, allow_root=False
        )
        if target_path.exists():
            raise FileSecurityError(f"Folder or file '{clean_name}' already exists")

        try:
            target_path.mkdir(parents=False, exist_ok=False)
        except OSError as exc:
            raise FileSecurityError(f"Unable to create folder: {exc}") from exc

        return FileOperationResponse(
            status="ok",
            operation="create_folder",
            root_id=root_id,
            rel_path=target_rel,
            message=f"Created folder '{clean_name}'",
        )

    @staticmethod
    def rename_item(root_id: str, root_path: str, rel_path: str, new_name: str) -> FileOperationResponse:
        clean_new = validate_single_name(new_name)
        source_path, norm_src = FileAccessPolicy.resolve_path(
            root_path, rel_path, must_exist=True, allow_root=False
        )
        parent_posix = PurePosixPath(norm_src).parent
        parent_rel = "" if str(parent_posix) == "." else str(parent_posix)
        dest_rel = f"{parent_rel}/{clean_new}" if parent_rel else clean_new
        dest_path, _ = FileAccessPolicy.resolve_path(
            root_path, dest_rel, must_exist=False, allow_root=False
        )
        if dest_path.exists():
            raise FileSecurityError(f"Target '{clean_new}' already exists")

        try:
            source_path.rename(dest_path)
        except OSError as exc:
            raise FileSecurityError(f"Unable to rename item: {exc}") from exc

        return FileOperationResponse(
            status="ok",
            operation="rename",
            root_id=root_id,
            rel_path=dest_rel,
            message=f"Renamed to '{clean_new}'",
        )

    @staticmethod
    def copy_or_move(
        *,
        operation: str,
        source_root_id: str,
        source_root_path: str,
        source_rel_path: str,
        dest_root_id: str,
        dest_root_path: str,
        dest_parent_rel_path: str,
        overwrite: bool = False,
    ) -> FileOperationResponse:
        src_path, norm_src = FileAccessPolicy.resolve_path(
            source_root_path, source_rel_path, must_exist=True, allow_root=False
        )
        dest_parent, norm_dest_parent = FileAccessPolicy.resolve_path(
            dest_root_path, dest_parent_rel_path, must_exist=True, allow_root=True
        )
        if not dest_parent.is_dir():
            raise FileSecurityError("Destination parent must be a directory")

        dest_rel = f"{norm_dest_parent}/{src_path.name}" if norm_dest_parent else src_path.name
        dest_path, _ = FileAccessPolicy.resolve_path(
            dest_root_path, dest_rel, must_exist=False, allow_root=False
        )

        # Prevent copying/moving a directory into itself or a descendant
        if src_path.is_dir():
            src_norm = Path(os.path.normcase(str(src_path)))
            dest_norm = Path(os.path.normcase(str(dest_path)))
            if dest_norm == src_norm or src_norm in dest_norm.parents:
                raise FileSecurityError("Cannot copy or move a folder into itself")

        if dest_path.exists():
            if not overwrite:
                raise FileSecurityError(f"Destination '{src_path.name}' already exists")
            if dest_path.is_dir() and not src_path.is_dir():
                raise FileSecurityError("Cannot overwrite a directory with a file")
            if not dest_path.is_dir() and src_path.is_dir():
                raise FileSecurityError("Cannot overwrite a file with a directory")

        try:
            if operation == "copy":
                if src_path.is_dir():
                    shutil.copytree(src_path, dest_path, dirs_exist_ok=overwrite)
                else:
                    shutil.copy2(src_path, dest_path)
            elif operation == "move":
                if dest_path.exists() and overwrite:
                    if dest_path.is_dir():
                        shutil.rmtree(dest_path)
                    else:
                        dest_path.unlink()
                shutil.move(str(src_path), str(dest_path))
            else:
                raise FileSecurityError(f"Unsupported operation: {operation}")
        except OSError as exc:
            raise FileSecurityError(f"Unable to {operation} item: {exc}") from exc

        return FileOperationResponse(
            status="ok",
            operation=operation,
            root_id=dest_root_id,
            rel_path=dest_rel,
            message=f"{operation.capitalize()}d '{src_path.name}'",
        )

    @staticmethod
    def delete_item(
        root_id: str,
        root_path: str,
        rel_path: str,
        *,
        confirm: bool,
    ) -> FileOperationResponse:
        if not confirm:
            raise FileSecurityError("Explicit confirmation is required to delete files or folders")

        target_path, norm_rel = FileAccessPolicy.resolve_path(
            root_path, rel_path, must_exist=True, allow_root=False
        )
        try:
            if target_path.is_dir():
                shutil.rmtree(target_path)
            else:
                target_path.unlink()
        except OSError as exc:
            raise FileSecurityError(f"Unable to delete item: {exc}") from exc

        return FileOperationResponse(
            status="ok",
            operation="delete",
            root_id=root_id,
            rel_path=norm_rel,
            message=f"Deleted '{target_path.name}'",
        )
