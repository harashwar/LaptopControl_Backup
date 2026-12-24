"""Extensible application adapter interface and generic Windows implementation."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import psutil

from agent.database.repositories import ApplicationRecord

PROTECTED_SYSTEM_EXECUTABLES = frozenset(
    {
        "system",
        "registry",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "services.exe",
        "lsass.exe",
        "svchost.exe",
        "winlogon.exe",
        "dwm.exe",
        "explorer.exe",
        "fontdrvhost.exe",
        "sihost.exe",
        "taskhostw.exe",
        "ctfmon.exe",
    }
)


@dataclass(frozen=True)
class AppRuntimeStatus:
    """Running state for a managed application."""

    running: bool
    process_count: int = 0
    available: bool = True
    detail: Optional[str] = None


@dataclass(frozen=True)
class AppActionResult:
    """Outcome of a launch or close action."""

    success: bool
    status: str  # 'launched', 'already_running', 'closed', 'close_requested', 'not_running', 'unavailable', 'requires_elevation', 'protected', 'failed'
    message: str
    running: bool


class AppAdapter(ABC):
    """Common adapter interface for Phase 2+ application integrations."""

    adapter_type: str = "base"

    @abstractmethod
    def identify(self, app: ApplicationRecord) -> str:
        """Return the canonical adapter identifier for the application."""

    @abstractmethod
    def is_available(self, app: ApplicationRecord) -> bool:
        """Return True if the application executable is present on disk."""

    @abstractmethod
    def is_running(self, app: ApplicationRecord) -> AppRuntimeStatus:
        """Inspect whether the application currently has active processes."""

    @abstractmethod
    def launch(self, app: ApplicationRecord) -> AppActionResult:
        """Launch the application safely without elevation or shell injection."""

    @abstractmethod
    def close(self, app: ApplicationRecord) -> AppActionResult:
        """Request graceful closure of the application without force-killing."""

    def health_status(self, app: ApplicationRecord) -> dict[str, object]:
        """Return combined availability and running-state report."""
        available = self.is_available(app)
        runtime = self.is_running(app) if available else AppRuntimeStatus(
            running=False, process_count=0, available=False, detail="Executable not found"
        )
        return {
            "app_id": app.id,
            "adapter_type": self.adapter_type,
            "available": available,
            "running": runtime.running,
            "process_count": runtime.process_count,
            "detail": runtime.detail,
        }


class GenericWindowsAppAdapter(AppAdapter):
    """Generic Windows desktop application adapter.

    Future specialized adapters (antigravity, vscode, terminal, browser) will
    subclass or sit alongside this adapter in Phase 3+.
    """

    adapter_type = "generic_windows"

    def identify(self, app: ApplicationRecord) -> str:
        return app.id

    def is_available(self, app: ApplicationRecord) -> bool:
        if not app.executable_path:
            return False
        try:
            p = Path(app.executable_path)
            return p.is_file()
        except OSError:
            return False

    @staticmethod
    def _matching_pids(app: ApplicationRecord) -> list[int]:
        if not app.executable_path:
            return []
        target_path = os.path.normcase(os.path.abspath(app.executable_path))
        target_name = os.path.basename(target_path).lower()
        if target_name in PROTECTED_SYSTEM_EXECUTABLES:
            return []

        alias_names = {target_name}
        if target_name == "wt.exe":
            alias_names.add("windowsterminal.exe")

        exact_pids: list[int] = []
        name_pids: list[int] = []
        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                info = proc.info
                exe = info.get("exe")
                name = (info.get("name") or "").lower()
                if name in PROTECTED_SYSTEM_EXECUTABLES:
                    continue
                if exe and os.path.normcase(os.path.abspath(exe)) == target_path:
                    exact_pids.append(int(info["pid"]))
                elif name in alias_names:
                    name_pids.append(int(info["pid"]))
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                continue
        return exact_pids if exact_pids else name_pids

    def is_running(self, app: ApplicationRecord) -> AppRuntimeStatus:
        available = self.is_available(app)
        pids = self._matching_pids(app)
        return AppRuntimeStatus(
            running=len(pids) > 0,
            process_count=len(pids),
            available=available,
        )

    def launch(self, app: ApplicationRecord) -> AppActionResult:
        if not self.is_available(app):
            return AppActionResult(
                success=False,
                status="unavailable",
                message=f"'{app.display_name}' executable is not available on disk.",
                running=False,
            )

        exe_path = os.path.abspath(app.executable_path or "")
        if os.path.basename(exe_path).lower() in PROTECTED_SYSTEM_EXECUTABLES:
            return AppActionResult(
                success=False,
                status="protected",
                message="Protected Windows system executables cannot be launched remotely.",
                running=False,
            )

        existing_pids = self._matching_pids(app)
        if existing_pids:
            return AppActionResult(
                success=True,
                status="already_running",
                message=f"'{app.display_name}' is already running.",
                running=True,
            )

        try:
            args = json.loads(app.launch_args or "[]")
            if not isinstance(args, list) or not all(isinstance(x, str) for x in args):
                args = []
        except json.JSONDecodeError:
            args = []

        creation_flags = 0
        if os.name == "nt":
            creation_flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

        try:
            subprocess.Popen(
                [exe_path, *args],
                cwd=os.path.dirname(exe_path) or None,
                shell=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                creationflags=creation_flags,
            )
            return AppActionResult(
                success=True,
                status="launched",
                message=f"Launched '{app.display_name}'.",
                running=True,
            )
        except OSError as exc:
            winerr = getattr(exc, "winerror", None)
            if winerr == 740 or isinstance(exc, PermissionError):
                return AppActionResult(
                    success=False,
                    status="requires_elevation",
                    message=f"'{app.display_name}' requires administrator privileges and cannot be elevated automatically.",
                    running=False,
                )
            return AppActionResult(
                success=False,
                status="failed",
                message=f"Failed to launch '{app.display_name}': {exc}",
                running=False,
            )

    def close(self, app: ApplicationRecord) -> AppActionResult:
        if not app.executable_path:
            return AppActionResult(
                success=False,
                status="unavailable",
                message=f"'{app.display_name}' has no executable path.",
                running=False,
            )

        exe_name = os.path.basename(app.executable_path).lower()
        if exe_name in PROTECTED_SYSTEM_EXECUTABLES:
            return AppActionResult(
                success=False,
                status="protected",
                message="Protected Windows system processes cannot be closed remotely.",
                running=False,
            )

        pids = self._matching_pids(app)
        if not pids:
            return AppActionResult(
                success=True,
                status="not_running",
                message=f"'{app.display_name}' is not running.",
                running=False,
            )

        sent_wm_close = self._send_wm_close_to_pids(set(pids))
        if not sent_wm_close:
            return AppActionResult(
                success=False,
                status="failed",
                message=f"Could not find a top-level window for '{app.display_name}' to request graceful close.",
                running=True,
            )

        # Wait briefly for graceful exit (never force-kill).
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            remaining = self._matching_pids(app)
            if not remaining:
                return AppActionResult(
                    success=True,
                    status="closed",
                    message=f"'{app.display_name}' closed gracefully.",
                    running=False,
                )
            time.sleep(0.25)

        return AppActionResult(
            success=False,
            status="close_requested",
            message=f"Graceful close requested for '{app.display_name}', but it is still open (may have unsaved work or prompts).",
            running=True,
        )

    @staticmethod
    def _send_wm_close_to_pids(target_pids: set[int]) -> bool:
        if os.name != "nt":
            return False
        try:
            user32 = ctypes.windll.user32
            WM_CLOSE = 0x0010
            matched_hwnds: list[int] = []

            EnumWindowsProc = ctypes.WINFUNCTYPE(
                ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p
            )

            def callback(hwnd: int, _lparam: int) -> bool:
                pid = ctypes.c_ulong()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value in target_pids and user32.IsWindowVisible(hwnd):
                    matched_hwnds.append(hwnd)
                return True

            user32.EnumWindows(EnumWindowsProc(callback), 0)
            for hwnd in matched_hwnds:
                user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            return len(matched_hwnds) > 0
        except Exception:
            return False


class AdapterRegistry:
    """Registry mapping adapter_type identifiers to AppAdapter implementations."""

    def __init__(self) -> None:
        generic = GenericWindowsAppAdapter()
        self._generic = generic
        # Phase 2 routes all discovered apps through GenericWindowsAppAdapter.
        # Future Phase 3+ adapters (antigravity, vscode, terminal, browser) will
        # register their specialized implementations here.
        self._adapters: dict[str, AppAdapter] = {
            "generic_windows": generic,
            "antigravity": generic,
            "vscode": generic,
            "terminal": generic,
            "browser": generic,
        }

    def get(self, adapter_type: str) -> AppAdapter:
        return self._adapters.get(adapter_type, self._generic)
