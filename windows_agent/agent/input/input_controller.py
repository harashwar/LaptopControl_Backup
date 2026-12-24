"""Low-level Win32 SendInput mouse controller with coordinate clamping and button tracking."""

from __future__ import annotations

import ctypes
import os
import threading
from ctypes import wintypes
from typing import Protocol


class MouseDriver(Protocol):
    """Abstract driver interface for testability and Windows SendInput execution."""

    def get_screen_size(self) -> tuple[int, int]: ...
    def get_cursor_pos(self) -> tuple[int, int]: ...
    def is_secure_desktop(self) -> bool: ...
    def move_abs(self, px: int, py: int) -> None: ...
    def button_down(self, button: str) -> None: ...
    def button_up(self, button: str) -> None: ...
    def scroll_vertical(self, wheel_delta: int) -> None: ...
    def scroll_horizontal(self, wheel_delta: int) -> None: ...


# Win32 SendInput structures
INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x01000
MOUSEEVENTF_ABSOLUTE = 0x8000
SM_CXSCREEN = 0
SM_CYSCREEN = 1
UOI_NAME = 2
DESKTOP_READOBJECTS = 0x0001


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


class Win32MouseDriver:
    """Windows SendInput mouse driver (never handles keyboard events)."""

    def get_screen_size(self) -> tuple[int, int]:
        if os.name != "nt":
            return (1920, 1080)
        user32 = ctypes.windll.user32
        w = max(1, int(user32.GetSystemMetrics(SM_CXSCREEN)))
        h = max(1, int(user32.GetSystemMetrics(SM_CYSCREEN)))
        return (w, h)

    def get_cursor_pos(self) -> tuple[int, int]:
        if os.name != "nt":
            return (0, 0)
        pt = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return (int(pt.x), int(pt.y))

    def is_secure_desktop(self) -> bool:
        """Return True if the active input desktop is not the normal user 'Default' desktop."""
        if os.name != "nt":
            return False
        user32 = ctypes.windll.user32
        hdesk = user32.OpenInputDesktop(0, False, DESKTOP_READOBJECTS)
        if not hdesk:
            # Cannot open input desktop -> likely UAC / Winlogon secure desktop
            return True
        try:
            buf = ctypes.create_unicode_buffer(128)
            needed = wintypes.DWORD()
            ok = user32.GetUserObjectInformationW(
                hdesk, UOI_NAME, buf, ctypes.sizeof(buf), ctypes.byref(needed)
            )
            if not ok:
                return True
            return buf.value.lower() != "default"
        finally:
            user32.CloseDesktop(hdesk)

    @staticmethod
    def _send_mouse(flags: int, dx: int = 0, dy: int = 0, mouse_data: int = 0) -> None:
        if os.name != "nt":
            return
        extra = ctypes.c_ulong(0)
        mi = _MOUSEINPUT(
            dx=dx,
            dy=dy,
            mouseData=ctypes.c_uint32(mouse_data).value,
            dwFlags=flags,
            time=0,
            dwExtraInfo=ctypes.pointer(extra),
        )
        inp = _INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=mi))
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    def move_abs(self, px: int, py: int) -> None:
        w, h = self.get_screen_size()
        cx = max(0, min(w - 1, px))
        cy = max(0, min(h - 1, py))
        norm_x = int((cx * 65535) / max(1, w - 1))
        norm_y = int((cy * 65535) / max(1, h - 1))
        self._send_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, dx=norm_x, dy=norm_y)

    def button_down(self, button: str) -> None:
        flag = {
            "left": MOUSEEVENTF_LEFTDOWN,
            "right": MOUSEEVENTF_RIGHTDOWN,
            "middle": MOUSEEVENTF_MIDDLEDOWN,
        }[button]
        self._send_mouse(flag)

    def button_up(self, button: str) -> None:
        flag = {
            "left": MOUSEEVENTF_LEFTUP,
            "right": MOUSEEVENTF_RIGHTUP,
            "middle": MOUSEEVENTF_MIDDLEUP,
        }[button]
        self._send_mouse(flag)

    def scroll_vertical(self, wheel_delta: int) -> None:
        self._send_mouse(MOUSEEVENTF_WHEEL, mouse_data=wheel_delta)

    def scroll_horizontal(self, wheel_delta: int) -> None:
        self._send_mouse(MOUSEEVENTF_HWHEEL, mouse_data=wheel_delta)


class InputController:
    """Safe desktop mouse controller tracking held buttons and clamping coordinates."""

    def __init__(self, driver: MouseDriver | None = None) -> None:
        self.driver = driver or Win32MouseDriver()
        self._lock = threading.Lock()
        self._held_buttons: set[str] = set()

    @property
    def held_buttons(self) -> set[str]:
        with self._lock:
            return set(self._held_buttons)

    def _ensure_safe_desktop(self) -> None:
        if self.driver.is_secure_desktop():
            self.release_all()
            raise PermissionError("Remote input is blocked on protected/secure Windows desktops.")

    def move_normalized(self, x: float, y: float) -> tuple[int, int]:
        self._ensure_safe_desktop()
        w, h = self.driver.get_screen_size()
        cx = max(0, min(w - 1, int(round(max(0.0, min(1.0, x)) * max(1, w - 1)))))
        cy = max(0, min(h - 1, int(round(max(0.0, min(1.0, y)) * max(1, h - 1)))))
        self.driver.move_abs(cx, cy)
        return (cx, cy)

    def move_relative(self, dx: float, dy: float) -> tuple[int, int]:
        self._ensure_safe_desktop()
        w, h = self.driver.get_screen_size()
        cur_x, cur_y = self.driver.get_cursor_pos()
        step_x = int(round(max(-1.0, min(1.0, dx)) * w))
        step_y = int(round(max(-1.0, min(1.0, dy)) * h))
        nx = max(0, min(w - 1, cur_x + step_x))
        ny = max(0, min(h - 1, cur_y + step_y))
        self.driver.move_abs(nx, ny)
        return (nx, ny)

    def button_down(self, button: str) -> None:
        if button not in ("left", "right", "middle"):
            raise ValueError(f"Unsupported button: {button}")
        self._ensure_safe_desktop()
        with self._lock:
            if button not in self._held_buttons:
                self.driver.button_down(button)
                self._held_buttons.add(button)

    def button_up(self, button: str) -> None:
        if button not in ("left", "right", "middle"):
            raise ValueError(f"Unsupported button: {button}")
        with self._lock:
            if button in self._held_buttons:
                self.driver.button_up(button)
                self._held_buttons.discard(button)

    def click(self, button: str) -> None:
        self.button_down(button)
        self.button_up(button)

    def double_click(self) -> None:
        self.click("left")
        self.click("left")

    def scroll(self, scroll_dy: float = 0.0, scroll_dx: float = 0.0) -> None:
        self._ensure_safe_desktop()
        # Standard Windows WHEEL_DELTA is 120 per notch
        dy_delta = int(round(max(-20.0, min(20.0, scroll_dy)) * 120))
        dx_delta = int(round(max(-20.0, min(20.0, scroll_dx)) * 120))
        if dy_delta != 0:
            self.driver.scroll_vertical(dy_delta)
        if dx_delta != 0:
            self.driver.scroll_horizontal(dx_delta)

    def release_all(self) -> None:
        with self._lock:
            for btn in list(self._held_buttons):
                try:
                    self.driver.button_up(btn)
                except Exception:
                    pass
            self._held_buttons.clear()
