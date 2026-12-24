"""Strict Pydantic models for Phase 4 Terminal Manager REST & WebSocket APIs."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class StrictTerminalModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateTerminalSessionRequest(StrictTerminalModel):
    directory_id: str = Field(..., min_length=1, max_length=128)


class SubmitCommandRequest(StrictTerminalModel):
    command: str = Field(..., min_length=1, max_length=8000)
    client_request_id: str = Field(..., min_length=1, max_length=128)
    timeout_seconds: int = Field(default=60, ge=5, le=300)


class RejectCommandRequest(StrictTerminalModel):
    reason: Optional[str] = Field(default=None, max_length=300)


class TerminalDirectoryOut(StrictTerminalModel):
    id: str
    path: str
    label: str
    is_active: bool
    created_at: str


class TerminalSessionOut(StrictTerminalModel):
    session_id: str
    device_id: str
    directory_id: Optional[str]
    working_dir: str
    status: Literal["active", "closed", "disconnected"]
    running_command_id: Optional[str] = None
    created_at: str
    last_activity_at: str
    closed_at: Optional[str] = None


class TerminalCommandOut(StrictTerminalModel):
    command_id: str
    session_id: str
    client_request_id: str
    command_text: str
    working_dir: str
    status: Literal[
        "pending_approval",
        "approved",
        "rejected",
        "running",
        "completed",
        "failed",
        "stopped",
        "timeout",
    ]
    is_high_risk: bool
    risk_reason: Optional[str] = None
    exit_code: Optional[int] = None
    output_truncated: bool = False
    stdout_preview: str = ""
    stderr_preview: str = ""
    created_at: str
    approved_at: Optional[str] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None


class TerminalWsAuthMessage(StrictTerminalModel):
    type: Literal["terminal.auth"]
    version: Literal["1.0.0"]
    device_id: str = Field(..., min_length=1, max_length=128)
    session_id: str = Field(..., min_length=1, max_length=128)
    timestamp: str = Field(..., min_length=1, max_length=64)
    signature: str = Field(..., min_length=1, max_length=512)
