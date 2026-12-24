"""Pydantic models for Phase 7 System Info, Storage, Power, and Volume Controls."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class DriveStorageInfo(BaseModel):
    mountpoint: str
    device: str
    fstype: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    used_percent: float


class StorageSummary(BaseModel):
    drives: list[DriveStorageInfo]


class PowerStatus(BaseModel):
    has_battery: bool
    battery_percent: Optional[float] = None
    is_charging: Optional[bool] = None
    power_plugged: Optional[bool] = None
    seconds_left: Optional[int] = None
    status_text: str


class VolumeStatus(BaseModel):
    volume_percent: int = Field(..., ge=0, le=100)
    is_muted: bool
    available: bool = True


class SetVolumeRequest(BaseModel):
    volume_percent: Optional[int] = Field(None, ge=0, le=100)
    delta: Optional[int] = Field(None, ge=-100, le=100)
    is_muted: Optional[bool] = None


class MediaControlRequest(BaseModel):
    action: Literal["previous", "play_pause", "next"]


class MediaControlResponse(BaseModel):
    status: str = "ok"
    action: str


class SystemOverviewResponse(BaseModel):
    device_name: str
    windows_version: str
    cpu_percent: Optional[float] = None
    ram_percent: Optional[float] = None
    ram_used_gb: Optional[float] = None
    ram_total_gb: Optional[float] = None
    agent_version: str
    storage: StorageSummary
    power: PowerStatus
    volume: VolumeStatus
