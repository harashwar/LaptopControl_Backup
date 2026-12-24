"""Headless ASGI entry point for Render production deployment (no PySide6 GUI dependency)."""

from __future__ import annotations

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app
from agent.logging_setup import configure_logging

_config = AgentConfig.from_env()
configure_logging(_config.log_level)
runtime = AgentRuntime.create(_config)
app = create_app(runtime)
