"""Strict Pydantic models for Phase 6 Screenshot and Screen Recording APIs."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class StrictMediaModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScreenshotRequest(StrictMediaModel):
    format: Literal["png", "jpeg"] = "jpeg"
    quality: int = Field(default=88, ge=20, le=95)


class RecordingRequest(StrictMediaModel):
    fps: int = Field(default=15, ge=5, le=30)
    max_width: int = Field(default=1920, ge=640, le=3840)
    max_height: int = Field(default=1080, ge=480, le=2160)


class RecordingStartRequest(StrictMediaModel):
    recording_id: str = Field(..., min_length=1, max_length=128)


class RecordingStopRequest(StrictMediaModel):
    recording_id: Optional[str] = Field(default=None, max_length=128)


class MediaItemOut(StrictMediaModel):
    id: str
    filename: str
    media_type: Literal["screenshot", "recording"]
    mime_type: str
    file_size: int
    width: int
    height: int
    duration_seconds: float
    sha256: str
    monitor_info: Optional[str] = None
    created_at: str
    status: Literal["capturing", "recording", "finalizing", "ready", "failed", "deleted"]


class RecordingStatusOut(StrictMediaModel):
    recording_id: Optional[str] = None
    media_id: Optional[str] = None
    status: Literal[
        "idle",
        "pending_approval",
        "approved",
        "rejected",
        "recording",
        "finalizing",
        "ready",
        "failed",
    ] = "idle"
    device_id: Optional[str] = None
    device_name: Optional[str] = None
    duration_seconds: float = 0.0
    fps: int = 15
    width: int = 0
    height: int = 0
    error_message: Optional[str] = None


class StorageUsageOut(StrictMediaModel):
    used_bytes: int
    limit_bytes: int
    warning: bool


class MediaWsAuthMessage(StrictMediaModel):
    type: Literal["media.auth"]
    version: Literal["1.0.0"]
    device_id: str = Field(..., min_length=1, max_length=128)
    session_id: str = Field(..., min_length=1, max_length=128)
    timestamp: str = Field(..., min_length=1, max_length=64)
    signature: str = Field(..., min_length=1, max_length=512)
