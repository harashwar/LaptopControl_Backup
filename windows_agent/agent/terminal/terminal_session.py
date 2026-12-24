"""In-memory runtime state for active Phase 4 terminal sessions and commands."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field


@dataclass
class ActiveCommandRuntime:
    command_id: str
    session_id: str
    device_id: str
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    stdout_chunks: list[str] = field(default_factory=list)
    stderr_chunks: list[str] = field(default_factory=list)

    def append_output(self, channel: str, text: str) -> None:
        if channel == "stderr":
            self.stderr_chunks.append(text)
        else:
            self.stdout_chunks.append(text)

    @property
    def stdout_text(self) -> str:
        return "".join(self.stdout_chunks)

    @property
    def stderr_text(self) -> str:
        return "".join(self.stderr_chunks)


@dataclass
class TerminalSessionState:
    session_id: str
    device_id: str
    directory_id: str | None
    working_dir: str
    status: str  # 'active', 'closed', 'disconnected'
    running_command_id: str | None = None
    created_at: str = ""
    last_activity_at: str = ""
    closed_at: str | None = None
