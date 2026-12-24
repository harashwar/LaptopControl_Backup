"""Strict Pydantic models for the Phase 3B versioned remote input protocol."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from agent.input.keyboard_controller import MODIFIER_KEYS, SUPPORTED_KEYS

INPUT_PROTOCOL_VERSION = "1.0.0"


class InputAuthMessage(BaseModel):
    """Initial WebSocket authentication frame (no credentials in URL)."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["input.auth"] = "input.auth"
    version: Literal["1.0.0"] = INPUT_PROTOCOL_VERSION
    control_id: Optional[str] = Field(default=None, min_length=1, max_length=64)
    keyboard_id: Optional[str] = Field(default=None, min_length=1, max_length=64)
    device_id: str = Field(min_length=1, max_length=64)
    session_id: str = Field(min_length=1, max_length=64)
    timestamp: str = Field(min_length=1, max_length=64)
    signature: str = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def _require_at_least_one_channel(self) -> "InputAuthMessage":
        if not self.control_id and not self.keyboard_id:
            raise ValueError("input.auth requires control_id and/or keyboard_id")
        return self


class InputAttachMessage(BaseModel):
    """Attach mouse or keyboard permission to an already-authenticated /ws/v1/input socket."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["keyboard.attach", "mouse.attach"]
    version: Literal["1.0.0"] = INPUT_PROTOCOL_VERSION
    target_id: str = Field(min_length=1, max_length=64)
    timestamp: str = Field(min_length=1, max_length=64)
    signature: str = Field(min_length=1, max_length=256)


class InputEventMessage(BaseModel):
    """Validated remote mouse or keyboard event."""

    model_config = ConfigDict(extra="forbid")

    type: Literal[
        "pointer_move",
        "button_down",
        "button_up",
        "click",
        "double_click",
        "scroll",
        "release_all",
        "key_down",
        "key_up",
        "text_input",
        "key_combination",
        "release_all_keys",
    ]
    version: Literal["1.0.0"] = INPUT_PROTOCOL_VERSION
    x: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    y: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    dx: Optional[float] = Field(default=None, ge=-1.0, le=1.0)
    dy: Optional[float] = Field(default=None, ge=-1.0, le=1.0)
    button: Optional[Literal["left", "right", "middle"]] = None
    scroll_dy: Optional[float] = Field(default=None, ge=-20.0, le=20.0)
    scroll_dx: Optional[float] = Field(default=None, ge=-20.0, le=20.0)
    key: Optional[str] = Field(default=None, min_length=1, max_length=24)
    modifiers: list[str] = Field(default_factory=list, max_length=4)
    text: Optional[str] = Field(default=None, min_length=1, max_length=500)

    @field_validator("key")
    @classmethod
    def _validate_key(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        norm = v.strip().lower()
        if norm not in SUPPORTED_KEYS:
            raise ValueError(f"Unsupported key: {v}")
        return norm

    @field_validator("modifiers")
    @classmethod
    def _validate_modifiers(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for m in v:
            nm = m.strip().lower()
            if nm not in MODIFIER_KEYS:
                raise ValueError(f"Unsupported modifier: {m}")
            out.append(nm)
        return out

    @model_validator(mode="after")
    def _validate_fields(self) -> "InputEventMessage":
        if self.type == "pointer_move":
            has_abs = self.x is not None and self.y is not None
            has_rel = self.dx is not None and self.dy is not None
            if not (has_abs or has_rel):
                raise ValueError("pointer_move requires (x, y) or (dx, dy)")
        elif self.type in ("button_down", "button_up", "click"):
            if self.button is None:
                raise ValueError(f"{self.type} requires button ('left', 'right', or 'middle')")
        elif self.type == "scroll":
            if self.scroll_dy is None and self.scroll_dx is None:
                raise ValueError("scroll requires scroll_dy or scroll_dx")
        elif self.type in ("key_down", "key_up"):
            if self.key is None:
                raise ValueError(f"{self.type} requires key")
        elif self.type == "text_input":
            if self.text is None:
                raise ValueError("text_input requires text")
        elif self.type == "key_combination":
            if self.key is None:
                raise ValueError("key_combination requires key")
        return self


class ControlSessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    protocol_version: str
    control_id: str
    status: str
    device_id: str
    device_name: str
