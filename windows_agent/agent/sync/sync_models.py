"""Pydantic models for Phase 8C Synchronization Engine and /api/v1/sync/ endpoints."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class SyncOutboxRecord(BaseModel):
    outbox_id: str
    entity_type: str
    entity_id: str
    sync_id: str
    operation: Literal["upsert", "delete"]
    payload: dict[str, Any]
    version: int = 1
    status: Literal["pending", "in_flight", "synced", "failed", "conflict"]
    retry_count: int = 0
    next_retry_at: str
    last_error: str = ""
    created_at: str
    updated_at: str
    synced_at: str = ""


class SyncPushItem(BaseModel):
    sync_id: str = Field(..., min_length=1, max_length=128)
    entity_type: str = Field(..., min_length=1, max_length=64)
    entity_id: str = Field(..., min_length=1, max_length=128)
    operation: Literal["upsert", "delete"] = "upsert"
    version: int = Field(1, ge=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    updated_at: str = ""
    deleted_at: Optional[str] = None


class SyncPushRequest(BaseModel):
    items: list[SyncPushItem] = Field(..., max_length=200)


class SyncPushResponse(BaseModel):
    accepted: int
    duplicates: int
    conflicts: int
    failed: int
    results: list[dict[str, Any]] = Field(default_factory=list)


class SyncPullResponse(BaseModel):
    entity_type: str
    since: str
    next_checkpoint: str
    items: list[dict[str, Any]]


class SyncStatusResponse(BaseModel):
    online: bool
    database_backend: str
    pending_count: int
    failed_count: int
    synced_count: int
    conflict_count: int
    last_synced_at: str = ""
    last_error: str = ""
    checkpoints: dict[str, str] = Field(default_factory=dict)


class SyncConflictItem(BaseModel):
    conflict_id: str
    entity_type: str
    entity_id: str
    local_version: int
    cloud_version: int
    resolution_policy: str
    winner: str
    details: dict[str, Any] = Field(default_factory=dict)
    resolved: bool = True
    created_at: str
