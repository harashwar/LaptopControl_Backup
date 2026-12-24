"""Pydantic models for Phase 7 File Manager APIs."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class ApprovedDirectory(BaseModel):
    dir_id: str
    label: str
    enabled: bool = True
    created_at: str
    updated_at: str


class ApprovedDirectoryAdmin(ApprovedDirectory):
    """Windows-only view that includes the local root_path for agent UI management."""

    root_path: str


class FileEntry(BaseModel):
    name: str
    root_id: str
    rel_path: str
    is_dir: bool
    size_bytes: int = 0
    modified_at: str
    created_at: str
    extension: str = ""
    is_readonly: bool = False
    is_hidden: bool = False


class FileListResponse(BaseModel):
    root_id: str
    root_label: str
    rel_path: str
    parent_rel_path: Optional[str] = None
    items: list[FileEntry]
    total_count: int


class FileMetadataResponse(BaseModel):
    root_id: str
    root_label: str
    entry: FileEntry
    mime_type: str = "application/octet-stream"


class FileSearchResponse(BaseModel):
    root_id: str
    query: str
    items: list[FileEntry]
    truncated: bool = False


class CreateFolderRequest(BaseModel):
    root_id: str = Field(..., min_length=1, max_length=64)
    parent_rel_path: str = Field("", max_length=1024)
    folder_name: str = Field(..., min_length=1, max_length=255)


class RenameItemRequest(BaseModel):
    root_id: str = Field(..., min_length=1, max_length=64)
    rel_path: str = Field(..., min_length=1, max_length=1024)
    new_name: str = Field(..., min_length=1, max_length=255)


class CopyMoveRequest(BaseModel):
    source_root_id: str = Field(..., min_length=1, max_length=64)
    source_rel_path: str = Field(..., min_length=1, max_length=1024)
    dest_root_id: str = Field(..., min_length=1, max_length=64)
    dest_parent_rel_path: str = Field("", max_length=1024)
    overwrite: bool = False


class DeleteItemRequest(BaseModel):
    root_id: str = Field(..., min_length=1, max_length=64)
    rel_path: str = Field(..., min_length=1, max_length=1024)
    confirm: bool = False


class FileOperationResponse(BaseModel):
    status: str
    operation: str
    root_id: str
    rel_path: str
    message: str = ""


class DownloadInitRequest(BaseModel):
    root_id: str = Field(..., min_length=1, max_length=64)
    rel_path: str = Field(..., min_length=1, max_length=1024)


class UploadInitRequest(BaseModel):
    root_id: str = Field(..., min_length=1, max_length=64)
    parent_rel_path: str = Field("", max_length=1024)
    file_name: str = Field(..., min_length=1, max_length=255)
    total_bytes: int = Field(..., ge=0)
    sha256: str = Field("", max_length=64)
    overwrite: bool = False


class FileTransferSession(BaseModel):
    transfer_id: str
    device_id: str
    direction: Literal["upload", "download"]
    root_id: str
    rel_path: str
    file_name: str
    total_bytes: int
    transferred_bytes: int
    sha256: str = ""
    status: Literal["pending", "active", "completed", "cancelled", "failed"]
    error_message: str = ""
    created_at: str
    updated_at: str
    completed_at: str = ""


class FileOperationEvent(BaseModel):
    id: int
    device_id: str
    operation: str
    root_id: str
    target_path: str
    status: str
    details: str
    timestamp: str
