"""System Information, Read-Only Power State, and Master Volume Control (lazy exports for cross-platform safety)."""

from __future__ import annotations

from typing import Any

__all__ = [
    "PowerManager",
    "SystemInfoCollector",
    "SystemService",
    "UnsupportedPlatformError",
    "VolumeError",
    "VolumeManager",
]


def __getattr__(name: str) -> Any:
    if name == "PowerManager":
        from agent.system_control.power_manager import PowerManager

        return PowerManager
    if name == "SystemInfoCollector":
        from agent.system_control.system_info import SystemInfoCollector

        return SystemInfoCollector
    if name == "SystemService":
        from agent.system_control.system_service import SystemService

        return SystemService
    if name in ("UnsupportedPlatformError", "VolumeError", "VolumeManager"):
        from agent.system_control import volume_manager

        return getattr(volume_manager, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
