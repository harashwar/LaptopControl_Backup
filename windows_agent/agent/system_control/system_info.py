"""System hardware, OS, and drive storage collector."""

from __future__ import annotations

import psutil

from agent.system.telemetry import collect_system_status
from agent.system_control.system_models import DriveStorageInfo, StorageSummary


class SystemInfoCollector:
    """Collects host telemetry and per-drive storage usage safely."""

    @staticmethod
    def get_host_telemetry():
        return collect_system_status(connection_status="connected")

    @staticmethod
    def get_storage_summary() -> StorageSummary:
        drives: list[DriveStorageInfo] = []
        seen_mounts: set[str] = set()
        try:
            partitions = psutil.disk_partitions(all=False)
        except Exception:
            partitions = []

        for part in partitions:
            mount = part.mountpoint
            if not mount or mount in seen_mounts:
                continue
            # Skip unready/optical/network drives gracefully
            if "cdrom" in (part.opts or "").lower():
                continue
            try:
                usage = psutil.disk_usage(mount)
            except OSError:
                continue
            seen_mounts.add(mount)
            drives.append(
                DriveStorageInfo(
                    mountpoint=mount,
                    device=part.device,
                    fstype=part.fstype or "",
                    total_bytes=int(usage.total),
                    used_bytes=int(usage.used),
                    free_bytes=int(usage.free),
                    used_percent=round(float(usage.percent), 1),
                )
            )
        return StorageSummary(drives=drives)
