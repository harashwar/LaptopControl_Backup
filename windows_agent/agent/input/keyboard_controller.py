"""Win32 SendInput keyboard controller with strict key whitelist and held-key tracking."""

from __future__ import annotations

import ctypes
import os
import threading
from ctypes import wintypes
from typing import Protocol

# Virtual-key codes for explicitly supported Phase 3C keys
SUPPORTED_KEYS: dict[str, int] = {
    **{chr(c).lower(): c for c in range(ord("A"), ord("Z") + 1)},
    **{str(d): ord(str(d)) for d in range(10)},
    "space": 0x20,
    "enter": 0x0D,
    "tab": 0x09,
    "backspace": 0x08,
    "delete": 0x2E,
    "escape": 0x1B,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "home": 0x24,
    "end": 0x23,
    "page_up": 0x21,
    "page_down": 0x22,
    "insert": 0x2D,
    "shift": 0x10,
    "ctrl": 0x11,
    "alt": 0x12,
    "win": 0x5B,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}

MODIFIER_KEYS = frozenset({"shift", "ctrl", "alt", "win"})

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

EXTENDED_VKS = frozenset({0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B})


class KeyboardDriver(Protocol):
    """Abstract keyboard driver interface for testability and Win32 execution."""

    def is_secure_desktop(self) -> bool: ...
    def key_down(self, vk: int) -> None: ...
    def key_up(self, vk: int) -> None: ...
    def send_unicode_char(self, code_unit: int) -> None: ...


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _MOUSEINPUT_PAD(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT_PAD), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


class Win32KeyboardDriver:
    """Windows SendInput keyboard driver."""

    def is_secure_desktop(self) -> bool:
        if os.name != "nt":
            return False
        user32 = ctypes.windll.user32
        hdesk = user32.OpenInputDesktop(0, False, 0x0001)
        if not hdesk:
            return True
        try:
            buf = ctypes.create_unicode_buffer(128)
            needed = wintypes.DWORD()
            ok = user32.GetUserObjectInformationW(hdesk, 2, buf, ctypes.sizeof(buf), ctypes.byref(needed))
            if not ok:
                return True
            return buf.value.lower() != "default"
        finally:
            user32.CloseDesktop(hdesk)

    @staticmethod
    def _send_key(w_vk: int, w_scan: int, flags: int) -> None:
        if os.name != "nt":
            return
        extra = ctypes.c_ulong(0)
        ki = _KEYBDINPUT(
            wVk=w_vk,
            wScan=w_scan,
            dwFlags=flags,
            time=0,
            dwExtraInfo=ctypes.pointer(extra),
        )
        inp = _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=ki))
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    def key_down(self, vk: int) -> None:
        flags = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
        self._send_key(vk, 0, flags)

    def key_up(self, vk: int) -> None:
        flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0)
        self._send_key(vk, 0, flags)

    def send_unicode_char(self, code_unit: int) -> None:
        self._send_key(0, code_unit, KEYEVENTF_UNICODE)
        self._send_key(0, code_unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)


class KeyboardController:
    """Validated keyboard controller tracking held keys and enforcing secure-desktop checks."""

    def __init__(self, driver: KeyboardDriver | None = None) -> None:
        self.driver = driver or Win32KeyboardDriver()
        self._lock = threading.Lock()
        self._held_keys: set[str] = set()

    @property
    def held_keys(self) -> set[str]:
        with self._lock:
            return set(self._held_keys)

    def _ensure_safe_desktop(self) -> None:
        if self.driver.is_secure_desktop():
            self.release_all_keys()
            raise PermissionError("Remote keyboard input is blocked on protected/secure Windows desktops.")

    @staticmethod
    def resolve_vk(key: str) -> int:
        norm = key.strip().lower()
        if norm not in SUPPORTED_KEYS:
            raise ValueError(f"Unsupported key: '{key}'")
        return SUPPORTED_KEYS[norm]

    def key_down(self, key: str) -> None:
        norm = key.strip().lower()
        vk = self.resolve_vk(norm)
        self._ensure_safe_desktop()
        with self._lock:
            self.driver.key_down(vk)
            self._held_keys.add(norm)

    def key_up(self, key: str) -> None:
        norm = key.strip().lower()
        vk = self.resolve_vk(norm)
        with self._lock:
            self.driver.key_up(vk)
            self._held_keys.discard(norm)

    def send_combination(self, modifiers: list[str], key: str) -> None:
        norm_mods: list[str] = []
        for m in modifiers:
            nm = m.strip().lower()
            if nm not in MODIFIER_KEYS:
                raise ValueError(f"Unsupported modifier: '{m}'")
            if nm not in norm_mods:
                norm_mods.append(nm)
        vk = self.resolve_vk(key)
        self._ensure_safe_desktop()
        with self._lock:
            pressed: list[str] = []
            try:
                for m in norm_mods:
                    self.driver.key_down(SUPPORTED_KEYS[m])
                    pressed.append(m)
                self.driver.key_down(vk)
                self.driver.key_up(vk)
            finally:
                for m in reversed(pressed):
                    try:
                        self.driver.key_up(SUPPORTED_KEYS[m])
                    except Exception:
                        pass

    def send_text(self, text: str) -> None:
        self._ensure_safe_desktop()
        with self._lock:
            for ch in text:
                if ch == "\n":
                    vk = SUPPORTED_KEYS["enter"]
                    self.driver.key_down(vk)
                    self.driver.key_up(vk)
                elif ch == "\r":
                    continue
                elif ch == "\t":
                    vk = SUPPORTED_KEYS["tab"]
                    self.driver.key_down(vk)
                    self.driver.key_up(vk)
                else:
                    utf16 = ch.encode("utf-16-le")
                    for idx in range(0, len(utf16), 2):
                        cu = int.from_bytes(utf16[idx : idx + 2], "little")
                        self.driver.send_unicode_char(cu)

    def release_all_keys(self) -> None:
        with self._lock:
            for k in list(self._held_keys):
                vk = SUPPORTED_KEYS.get(k)
                if vk is not None:
                    try:
                        self.driver.key_up(vk)
                    except Exception:
                        pass
            self._held_keys.clear()
