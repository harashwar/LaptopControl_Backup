"""Shared JSON protocol envelope and typed message validation."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from agent import PROTOCOL_VERSION


class ProtocolError(BaseModel):
    """Safe, structured protocol error."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=256)
    retryable: bool = False


class ProtocolEnvelope(BaseModel):
    """Versioned WebSocket message envelope matching shared/protocol/schema.json."""

    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1, max_length=64)
    version: Literal["1.0.0"] = PROTOCOL_VERSION
    message_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_id: Optional[str] = None
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    payload: dict[str, Any] = Field(default_factory=dict)
    error: Optional[ProtocolError] = None


def make_message(
    msg_type: str,
    payload: Optional[dict[str, Any]] = None,
    session_id: Optional[str] = None,
    error: Optional[ProtocolError] = None,
) -> dict[str, Any]:
    """Build a serialized protocol envelope dictionary."""
    env = ProtocolEnvelope(
        type=msg_type,
        session_id=session_id,
        payload=payload or {},
        error=error,
    )
    return env.model_dump()


def make_error_message(
    code: str,
    message: str,
    retryable: bool = False,
    msg_type: str = "error",
    session_id: Optional[str] = None,
) -> dict[str, Any]:
    """Build a serialized protocol error envelope dictionary."""
    return make_message(
        msg_type=msg_type,
        payload={},
        session_id=session_id,
        error=ProtocolError(code=code, message=message, retryable=retryable),
    )
