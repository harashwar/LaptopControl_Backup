"""Strict Pydantic models for Phase 5 Antigravity Integration & Task Queue."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class StrictAntigravityModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


TaskStatus = Literal[
    "queued",
    "waiting_for_approval",
    "submitting",
    "running",
    "completed",
    "failed",
    "needs_attention",
    "cancelled",
    "paused",
]


class RegisterProjectRequest(StrictAntigravityModel):
    path: str = Field(..., min_length=1, max_length=500)
    name: Optional[str] = Field(default=None, max_length=120)


class SubmitAntigravityTaskRequest(StrictAntigravityModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    prompt: str = Field(..., min_length=1, max_length=4000)
    client_request_id: str = Field(..., min_length=1, max_length=128)


class ReorderTaskRequest(StrictAntigravityModel):
    new_position: int = Field(..., ge=1, le=1000)


class AntigravityProjectOut(StrictAntigravityModel):
    id: str
    name: str
    path: str
    is_active: bool
    created_at: str


class AntigravityStatusOut(StrictAntigravityModel):
    installed: bool
    running: bool
    executable_path: Optional[str] = None
    active_workspace: Optional[str] = None
    window_title: Optional[str] = None
    automation_active: bool = False
    queue_state: Literal["running", "paused"] = "running"
    current_task_id: Optional[str] = None


class AntigravityTaskOut(StrictAntigravityModel):
    task_id: str
    project_id: str
    project_name: str
    prompt_text: str
    status: TaskStatus
    queue_position: int
    result_summary: Optional[str] = None
    error_message: Optional[str] = None
    confidence_score: float = 0.0
    created_at: str
    approved_at: Optional[str] = None
    submitted_at: Optional[str] = None
    completed_at: Optional[str] = None


class AntigravityQueueOut(StrictAntigravityModel):
    state: Literal["running", "paused"]
    current_task_id: Optional[str] = None
    tasks: list[AntigravityTaskOut]


class AntigravityWsAuthMessage(StrictAntigravityModel):
    type: Literal["antigravity.auth"]
    version: Literal["1.0.0"]
    device_id: str = Field(..., min_length=1, max_length=128)
    session_id: str = Field(..., min_length=1, max_length=128)
    timestamp: str = Field(..., min_length=1, max_length=64)
    signature: str = Field(..., min_length=1, max_length=512)
