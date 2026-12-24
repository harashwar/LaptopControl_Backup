"""System telemetry collector for Windows status reporting."""

from __future__ import annotations

import platform
import socket
from typing import Optional

import psutil
from pydantic import BaseModel

from agent import __version__


class SystemStatus(BaseModel):
    """Typed laptop status payload matching the shared protocol."""

    device_name: str
    windows_version: str
    cpu_percent: Optional[float] = None
    ram_percent: Optional[float] = None
    ram_used_gb: Optional[float] = None
    ram_total_gb: Optional[float] = None
    battery_percent: Optional[float] = None
    is_charging: Optional[bool] = None
    connection_status: str = "connected"
    agent_version: str = __version__


def _safe_windows_version() -> str:
    try:
        release = platform.release()
        version = platform.version()
        system = platform.system()
        if system == "Windows" and version:
            build_parts = version.split(".")
            if len(build_parts) >= 3 and build_parts[2].isdigit() and int(build_parts[2]) >= 22000:
                return f"Windows 11 ({version})"
            return f"Windows {release} ({version})"
        return f"{system} {release} ({version})".strip()
    except Exception:
        return "Unknown"


def collect_system_status(connection_status: str = "connected") -> SystemStatus:
    """Collect current Windows host metrics with graceful handling of unavailable sensors."""
    try:
        device_name = socket.gethostname() or "Windows-PC"
    except Exception:
        device_name = "Windows-PC"

    cpu_percent: Optional[float] = None
    try:
        cpu_percent = round(float(psutil.cpu_percent(interval=None)), 1)
    except Exception:
        cpu_percent = None

    ram_percent: Optional[float] = None
    ram_used_gb: Optional[float] = None
    ram_total_gb: Optional[float] = None
    try:
        mem = psutil.virtual_memory()
        ram_percent = round(float(mem.percent), 1)
        ram_used_gb = round(mem.used / (1024**3), 2)
        ram_total_gb = round(mem.total / (1024**3), 2)
    except Exception:
        pass

    battery_percent: Optional[float] = None
    is_charging: Optional[bool] = None
    try:
        batt = psutil.sensors_battery()
        if batt is not None:
            battery_percent = round(float(batt.percent), 1)
            is_charging = bool(batt.power_plugged)
    except Exception:
        pass

    return SystemStatus(
        device_name=device_name,
        windows_version=_safe_windows_version(),
        cpu_percent=cpu_percent,
        ram_percent=ram_percent,
        ram_used_gb=ram_used_gb,
        ram_total_gb=ram_total_gb,
        battery_percent=battery_percent,
        is_charging=is_charging,
        connection_status=connection_status,
        agent_version=__version__,
    )
