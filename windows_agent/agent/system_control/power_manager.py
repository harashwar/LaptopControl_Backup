"""Read-only Windows battery and power state provider (no shutdown/restart/sleep)."""

from __future__ import annotations

import psutil

from agent.system_control.system_models import PowerStatus


class PowerManager:
    """Provides read-only battery percentage, AC status, and remaining time."""

    @staticmethod
    def get_power_status() -> PowerStatus:
        try:
            batt = psutil.sensors_battery()
        except Exception:
            batt = None

        if batt is None:
            return PowerStatus(
                has_battery=False,
                battery_percent=None,
                is_charging=None,
                power_plugged=True,
                seconds_left=None,
                status_text="AC Power (No battery detected)",
            )

        pct = round(float(batt.percent), 1)
        plugged = bool(batt.power_plugged)
        secs = None
        if batt.secsleft not in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN, -1, -2):
            try:
                secs = max(0, int(batt.secsleft))
            except Exception:
                secs = None

        if plugged:
            status_text = "Charging" if pct < 100.0 else "Fully Charged (AC)"
        else:
            status_text = "On Battery"

        return PowerStatus(
            has_battery=True,
            battery_percent=pct,
            is_charging=plugged,
            power_plugged=plugged,
            seconds_left=secs,
            status_text=status_text,
        )
