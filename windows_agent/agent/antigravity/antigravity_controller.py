"""Visible desktop automation controller for launching Antigravity and submitting prompts."""

from __future__ import annotations

import ctypes
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

from agent.input.keyboard_controller import KeyboardController


class AntigravityAutomationError(Exception):
    """Raised when visible Antigravity automation fails or is aborted."""


class AntigravityController:
    """Performs visible, abortable desktop operations for Antigravity IDE."""

    def __init__(self, keyboard: Optional[KeyboardController] = None) -> None:
        self._keyboard = keyboard or KeyboardController()
        self._stop_event = threading.Event()

    def request_stop(self) -> None:
        self._stop_event.set()
        self._keyboard.release_all_keys()

    def clear_stop(self) -> None:
        self._stop_event.clear()

    @property
    def is_stopped(self) -> bool:
        return self._stop_event.is_set()

    def launch_antigravity(
        self,
        executable_path: str,
        project_path: Optional[Path] = None,
    ) -> None:
        exe = Path(executable_path)
        if not exe.exists():
            raise AntigravityAutomationError("Antigravity executable not found")
        argv = [str(exe)]
        if project_path is not None:
            argv.append(str(project_path))
        subprocess.Popen(
            argv,
            cwd=str(project_path or exe.parent),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def focus_window(self, hwnd: Optional[int]) -> bool:
        if os.name != "nt" or not hwnd:
            return False
        user32 = ctypes.windll.user32
        SW_RESTORE = 9
        user32.ShowWindow(hwnd, SW_RESTORE)
        return bool(user32.SetForegroundWindow(hwnd))

    def submit_prompt_visibly(self, *, hwnd: Optional[int], prompt_text: str) -> None:
        """Focus Antigravity, open the chat composer (Ctrl+L), type prompt, and press Enter."""
        if self._stop_event.is_set():
            raise AntigravityAutomationError("Automation stopped by user")
        if self._keyboard.driver.is_secure_desktop():
            raise AntigravityAutomationError("Blocked: Windows secure/UAC desktop is active")

        if os.name == "nt":
            if not hwnd or not self.focus_window(hwnd):
                raise AntigravityAutomationError("Could not focus Antigravity window")
            time.sleep(0.25)

        if self._stop_event.is_set():
            raise AntigravityAutomationError("Automation stopped by user")

        # Open / focus Antigravity agent chat input
        self._keyboard.send_combination(["ctrl"], "l")
        time.sleep(0.2)

        if self._stop_event.is_set():
            raise AntigravityAutomationError("Automation stopped by user")

        # Type prompt line-by-line (Shift+Enter for newlines so it doesn't submit early)
        lines = prompt_text.replace("\r\n", "\n").split("\n")
        for idx, line in enumerate(lines):
            if self._stop_event.is_set():
                raise AntigravityAutomationError("Automation stopped by user")
            if line:
                self._keyboard.send_text(line)
            if idx < len(lines) - 1:
                self._keyboard.send_combination(["shift"], "enter")
                time.sleep(0.05)

        time.sleep(0.15)
        if self._stop_event.is_set():
            raise AntigravityAutomationError("Automation stopped by user")
        self._keyboard.send_combination([], "enter")
