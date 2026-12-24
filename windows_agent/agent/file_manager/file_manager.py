"""Directory listing, metadata, sorting, and bounded search within approved roots."""

from __future__ import annotations

import mimetypes
import os
import stat
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Literal, Optional

from agent.file_manager.file_access_policy import FileAccessPolicy, FileSecurityError, is_protected_path
from agent.file_manager.file_models import (
    FileEntry,
    FileListResponse,
    FileMetadataResponse,
    FileSearchResponse,
)

MAX_LIST_LIMIT = 500
MAX_SEARCH_RESULTS = 200
MAX_SEARCH_VISITED = 5000


def _iso_from_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _build_entry(item: Path, root_id: str, rel_path: str) -> FileEntry:
    st = item.stat()
    is_dir = item.is_dir()
    attrs = getattr(st, "st_file_attributes", 0)
    is_hidden = bool(attrs & getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x2)) or item.name.startswith(".")
    is_readonly = bool(attrs & getattr(stat, "FILE_ATTRIBUTE_READONLY", 0x1))
    return FileEntry(
        name=item.name,
        root_id=root_id,
        rel_path=rel_path,
        is_dir=is_dir,
        size_bytes=0 if is_dir else int(st.st_size),
        modified_at=_iso_from_ts(st.st_mtime),
        created_at=_iso_from_ts(st.st_ctime),
        extension="" if is_dir else item.suffix.lower(),
        is_readonly=is_readonly,
        is_hidden=is_hidden,
    )


class FileManager:
    """Read-only browsing, metadata, and search operations over approved directories."""

    @staticmethod
    def list_directory(
        root_id: str,
        root_label: str,
        root_path: str,
        rel_path: str = "",
        *,
        sort_by: Literal["name", "size", "modified", "type"] = "name",
        descending: bool = False,
        include_hidden: bool = False,
        limit: int = MAX_LIST_LIMIT,
        offset: int = 0,
    ) -> FileListResponse:
        target_dir, norm_rel = FileAccessPolicy.resolve_path(root_path, rel_path, must_exist=True, allow_root=True)
        if not target_dir.is_dir():
            raise FileSecurityError("Target path is not a directory")

        entries: list[FileEntry] = []
        try:
            with os.scandir(target_dir) as it:
                for de in it:
                    child_path = Path(de.path)
                    try:
                        resolved_child = Path(os.path.realpath(child_path))
                        if not FileAccessPolicy._is_within(resolved_child, Path(os.path.realpath(root_path))):
                            continue
                        if is_protected_path(resolved_child):
                            continue
                        child_rel = f"{norm_rel}/{de.name}" if norm_rel else de.name
                        entry = _build_entry(resolved_child, root_id, child_rel)
                        if not include_hidden and entry.is_hidden:
                            continue
                        entries.append(entry)
                    except OSError:
                        continue
        except PermissionError as exc:
            raise FileSecurityError("Permission denied reading directory") from exc

        def _sort_key(e: FileEntry):
            # Directories always first unless sorting strictly by size
            dir_rank = 0 if e.is_dir else 1
            if sort_by == "size":
                return (dir_rank, e.size_bytes, e.name.lower())
            if sort_by == "modified":
                return (dir_rank, e.modified_at, e.name.lower())
            if sort_by == "type":
                return (dir_rank, e.extension, e.name.lower())
            return (dir_rank, e.name.lower())

        entries.sort(key=_sort_key, reverse=descending)
        if descending:
            # Keep directories grouped above files even on descending sort
            dirs = [e for e in entries if e.is_dir]
            files = [e for e in entries if not e.is_dir]
            entries = dirs + files

        total = len(entries)
        capped_limit = max(1, min(limit, MAX_LIST_LIMIT))
        safe_offset = max(0, offset)
        sliced = entries[safe_offset : safe_offset + capped_limit]

        parent_rel: Optional[str] = None
        if norm_rel:
            parent_p = PurePosixPath(norm_rel).parent
            parent_rel = "" if str(parent_p) == "." else str(parent_p)

        return FileListResponse(
            root_id=root_id,
            root_label=root_label,
            rel_path=norm_rel,
            parent_rel_path=parent_rel,
            items=sliced,
            total_count=total,
        )

    @staticmethod
    def get_metadata(root_id: str, root_label: str, root_path: str, rel_path: str) -> FileMetadataResponse:
        target, norm_rel = FileAccessPolicy.resolve_path(root_path, rel_path, must_exist=True, allow_root=True)
        entry = _build_entry(target, root_id, norm_rel)
        mime_type = "inode/directory" if entry.is_dir else (mimetypes.guess_type(target.name)[0] or "application/octet-stream")
        return FileMetadataResponse(root_id=root_id, root_label=root_label, entry=entry, mime_type=mime_type)

    @staticmethod
    def search(
        root_id: str,
        root_path: str,
        query: str,
        rel_path: str = "",
        *,
        max_results: int = 100,
    ) -> FileSearchResponse:
        q = (query or "").strip().lower()
        if not q:
            raise FileSecurityError("Search query cannot be empty")
        start_dir, base_rel = FileAccessPolicy.resolve_path(root_path, rel_path, must_exist=True, allow_root=True)
        if not start_dir.is_dir():
            raise FileSecurityError("Search target must be a directory")

        root_real = Path(os.path.realpath(root_path))
        cap = max(1, min(max_results, MAX_SEARCH_RESULTS))
        results: list[FileEntry] = []
        visited = 0
        truncated = False

        stack: list[tuple[Path, str]] = [(start_dir, base_rel)]
        while stack:
            cur_dir, cur_rel = stack.pop()
            try:
                with os.scandir(cur_dir) as it:
                    for de in it:
                        visited += 1
                        if visited > MAX_SEARCH_VISITED:
                            truncated = True
                            break
                        try:
                            resolved_child = Path(os.path.realpath(de.path))
                            if not FileAccessPolicy._is_within(resolved_child, root_real):
                                continue
                            if is_protected_path(resolved_child):
                                continue
                            child_rel = f"{cur_rel}/{de.name}" if cur_rel else de.name
                            if q in de.name.lower():
                                results.append(_build_entry(resolved_child, root_id, child_rel))
                                if len(results) >= cap:
                                    truncated = True
                                    break
                            if de.is_dir(follow_symlinks=False):
                                stack.append((resolved_child, child_rel))
                        except OSError:
                            continue
            except OSError:
                continue
            if truncated:
                break

        return FileSearchResponse(root_id=root_id, query=query.strip(), items=results, truncated=truncated)
