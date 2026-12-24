"""Antigravity IDE installation, process, and active-workspace detector."""

from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import psutil

from agent.database.repositories import ApplicationRepository


@dataclass(frozen=True)
class AntigravityDetectionResult:
    installed: bool
    running: bool
    executable_path: Optional[str]
    window_title: Optional[str]
    active_workspace: Optional[str]
    window_handle: Optional[int]


def _find_antigravity_window() -> tuple[Optional[int], Optional[str]]:
    """Enumerate visible top-level windows to find the Antigravity IDE window title."""
    if os.name != "nt":
        return None, None
    user32 = ctypes.windll.user32
    found: list[tuple[int, str]] = []
    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd: int, _: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if "antigravity" in title.lower() and "laptopcontrol" not in title.lower():
            found.append((int(hwnd), title))
        return True

    user32.EnumWindows(enum_proc(_cb), 0)
    if not found:
        return None, None
    return found[0]


def _extract_workspace(title: Optional[str]) -> Optional[str]:
    if not title:
        return None
    # Typical title: "app_control (Workspace) - Antigravity"
    if "(Workspace)" in title:
        return title.split("(Workspace)", 1)[0].strip()
    if " - " in title:
        return title.split(" - ", 1)[0].strip()
    return title.strip()


class AntigravityDetector:
    """Detects Antigravity installation, running status, and active workspace."""

    def __init__(self, app_repo: Optional[ApplicationRepository] = None) -> None:
        self._app_repo = app_repo

    def find_executable(self) -> Optional[str]:
        if self._app_repo is not None:
            for app in self._app_repo.list_all():
                if app.adapter_type == "antigravity" and app.executable_path:
                    if Path(app.executable_path).exists():
                        return app.executable_path
        local_app = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            Path(local_app) / "Programs" / "Antigravity IDE" / "Antigravity IDE.exe",
            Path(local_app) / "Programs" / "Antigravity" / "Antigravity.exe",
        ]
        for c in candidates:
            if c.exists():
                return str(c)
        return None

    def detect(self) -> AntigravityDetectionResult:
        exe = self.find_executable()
        installed = exe is not None

        running = False
        for proc in psutil.process_iter(["name", "exe"]):
            try:
                pname = (proc.info.get("name") or "").lower()
                pexe = (proc.info.get("exe") or "").lower()
                if "antigravity" in pname or (exe and pexe == exe.lower()):
                    running = True
                    break
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        hwnd, title = _find_antigravity_window()
        if hwnd is not None:
            running = True

        return AntigravityDetectionResult(
            installed=installed,
            running=running,
            executable_path=exe,
            window_title=title,
            active_workspace=_extract_workspace(title),
            window_handle=hwnd,
        )
