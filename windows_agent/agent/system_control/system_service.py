"""System info & explicit volume control service with audit logging."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from agent.database.repositories import Database
from agent.system_control.power_manager import PowerManager
from agent.system_control.system_info import SystemInfoCollector
from agent.system_control.system_models import (
    MediaControlResponse,
    PowerStatus,
    StorageSummary,
    SystemOverviewResponse,
    VolumeStatus,
)
from agent.system_control.volume_manager import VolumeManager


class SystemService:
    """Provides system telemetry, storage, read-only power, and explicit volume control."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def get_overview(self) -> SystemOverviewResponse:
        tel = SystemInfoCollector.get_host_telemetry()
        storage = SystemInfoCollector.get_storage_summary()
        power = PowerManager.get_power_status()
        volume = VolumeManager.get_volume()
        return SystemOverviewResponse(
            device_name=tel.device_name,
            windows_version=tel.windows_version,
            cpu_percent=tel.cpu_percent,
            ram_percent=tel.ram_percent,
            ram_used_gb=tel.ram_used_gb,
            ram_total_gb=tel.ram_total_gb,
            agent_version=tel.agent_version,
            storage=storage,
            power=power,
            volume=volume,
        )

    def get_storage(self) -> StorageSummary:
        return SystemInfoCollector.get_storage_summary()

    def get_power(self) -> PowerStatus:
        return PowerManager.get_power_status()

    def get_volume(self) -> VolumeStatus:
        return VolumeManager.get_volume()

    def update_volume(
        self,
        device_id: str,
        *,
        volume_percent: Optional[int] = None,
        delta: Optional[int] = None,
        is_muted: Optional[bool] = None,
    ) -> VolumeStatus:
        status = VolumeManager.update_volume(
            volume_percent=volume_percent,
            delta=delta,
            is_muted=is_muted,
        )
        self._db.execute(
            """
            INSERT INTO file_operation_events (device_id, operation, root_id, target_path, status, details, timestamp)
            VALUES (?, 'system_volume', '', 'master_volume', 'ok', ?, ?)
            """,
            (
                device_id,
                f"volume={status.volume_percent}% muted={status.is_muted}",
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        return status

    def send_media_action(self, device_id: str, action: str) -> MediaControlResponse:
        executed = VolumeManager.send_media_key(action)
        self._db.execute(
            """
            INSERT INTO file_operation_events (device_id, operation, root_id, target_path, status, details, timestamp)
            VALUES (?, 'system_media', '', 'media_playback', 'ok', ?, ?)
            """,
            (device_id, f"action={executed}", datetime.now(timezone.utc).isoformat()),
        )
        return MediaControlResponse(status="ok", action=executed)
