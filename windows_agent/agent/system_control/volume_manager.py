"""Windows Core Audio master volume controller via Win32 COM (ctypes, no shell)."""

from __future__ import annotations

import ctypes
import sys
from ctypes import POINTER, Structure, byref, c_float, c_int, c_uint, c_uint8, c_uint16, c_uint32, c_void_p
from functools import lru_cache

from agent.system_control.system_models import VolumeStatus


class VolumeError(Exception):
    """Raised when Windows master audio endpoint cannot be queried or adjusted."""


class UnsupportedPlatformError(VolumeError):
    """Raised when Windows-only hardware control is invoked on a non-Windows host."""


class _GUID(Structure):
    _fields_ = [
        ("Data1", c_uint32),
        ("Data2", c_uint16),
        ("Data3", c_uint16),
        ("Data4", c_uint8 * 8),
    ]


def _guid(s: str) -> _GUID:
    import uuid

    u = uuid.UUID(s)
    return _GUID.from_buffer_copy(u.bytes_le)


@lru_cache(maxsize=1)
def _audio_guids() -> tuple[_GUID, _GUID, _GUID]:
    return (
        _guid("BCDE0395-E52F-467C-8E3D-C4579291692E"),  # CLSID_MMDeviceEnumerator
        _guid("A95664D2-9614-4F35-A746-DE8DB63617E6"),  # IID_IMMDeviceEnumerator
        _guid("5CDF2C82-841E-4546-9722-0CF74078229A"),  # IID_IAudioEndpointVolume
    )


_CLSCTX_ALL = 23  # INPROC_SERVER | INPROC_HANDLER | LOCAL_SERVER
_E_RENDER = 0
_E_MULTIMEDIA = 1


def _require_windows() -> None:
    if sys.platform != "win32":
        raise UnsupportedPlatformError("Windows audio/media hardware control is not supported on this platform")


def _com_call(obj_ptr: c_void_p, vtable_index: int, restype, argtypes, *args):
    vtable = ctypes.cast(obj_ptr, POINTER(POINTER(c_void_p))).contents
    fn_type = ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)
    fn = fn_type(vtable[vtable_index])
    return fn(obj_ptr, *args)


class _EndpointHandle:
    """Context manager acquiring COM IAudioEndpointVolume for the default render device."""

    def __init__(self) -> None:
        _require_windows()
        self._ole32 = ctypes.windll.ole32  # type: ignore[attr-defined]
        self._co_init = False
        self._enumerator = c_void_p()
        self._device = c_void_p()
        self._volume = c_void_p()

    def __enter__(self) -> c_void_p:
        clsid_enum, iid_enum, iid_vol = _audio_guids()
        hr = self._ole32.CoInitialize(None)
        if hr in (0, 1):
            self._co_init = True

        hr = self._ole32.CoCreateInstance(
            byref(clsid_enum),
            None,
            _CLSCTX_ALL,
            byref(iid_enum),
            byref(self._enumerator),
        )
        if hr != 0 or not self._enumerator.value:
            raise VolumeError(f"CoCreateInstance(MMDeviceEnumerator) failed: 0x{hr & 0xFFFFFFFF:08X}")

        hr = _com_call(
            self._enumerator,
            4,
            ctypes.c_long,
            [c_int, c_int, POINTER(c_void_p)],
            _E_RENDER,
            _E_MULTIMEDIA,
            byref(self._device),
        )
        if hr != 0 or not self._device.value:
            raise VolumeError("No default audio output device available")

        hr = _com_call(
            self._device,
            3,
            ctypes.c_long,
            [POINTER(_GUID), c_uint32, c_void_p, POINTER(c_void_p)],
            byref(iid_vol),
            _CLSCTX_ALL,
            None,
            byref(self._volume),
        )
        if hr != 0 or not self._volume.value:
            raise VolumeError(f"IMMDevice.Activate(IAudioEndpointVolume) failed: 0x{hr & 0xFFFFFFFF:08X}")

        return self._volume

    def __exit__(self, exc_type, exc, tb) -> None:
        for ptr in (self._volume, self._device, self._enumerator):
            if ptr and ptr.value:
                try:
                    _com_call(ptr, 2, c_uint, [])
                except Exception:
                    pass
        if self._co_init:
            try:
                self._ole32.CoUninitialize()
            except Exception:
                pass


class VolumeManager:
    """Thread-safe Windows master volume and mute controller."""

    @staticmethod
    def get_volume() -> VolumeStatus:
        if sys.platform != "win32":
            return VolumeStatus(volume_percent=0, is_muted=False, available=False)
        try:
            with _EndpointHandle() as vol:
                scalar = c_float()
                muted = c_int()
                hr1 = _com_call(vol, 9, ctypes.c_long, [POINTER(c_float)], byref(scalar))
                hr2 = _com_call(vol, 15, ctypes.c_long, [POINTER(c_int)], byref(muted))
                if hr1 != 0 or hr2 != 0:
                    raise VolumeError("Failed to query master audio volume")
                pct = max(0, min(100, int(round(scalar.value * 100.0))))
                return VolumeStatus(volume_percent=pct, is_muted=bool(muted.value), available=True)
        except VolumeError:
            return VolumeStatus(volume_percent=0, is_muted=False, available=False)

    @staticmethod
    def set_volume(volume_percent: int) -> VolumeStatus:
        _require_windows()
        clamped = max(0, min(100, int(volume_percent)))
        with _EndpointHandle() as vol:
            scalar = c_float(clamped / 100.0)
            hr = _com_call(vol, 7, ctypes.c_long, [c_float, c_void_p], scalar, None)
            if hr != 0:
                raise VolumeError(f"SetMasterVolumeLevelScalar failed: 0x{hr & 0xFFFFFFFF:08X}")
        return VolumeManager.get_volume()

    @staticmethod
    def set_mute(is_muted: bool) -> VolumeStatus:
        _require_windows()
        with _EndpointHandle() as vol:
            hr = _com_call(vol, 14, ctypes.c_long, [c_int, c_void_p], c_int(1 if is_muted else 0), None)
            if hr != 0:
                raise VolumeError(f"SetMute failed: 0x{hr & 0xFFFFFFFF:08X}")
        return VolumeManager.get_volume()

    @staticmethod
    def update_volume(
        *,
        volume_percent: int | None = None,
        delta: int | None = None,
        is_muted: bool | None = None,
    ) -> VolumeStatus:
        _require_windows()
        current = VolumeManager.get_volume()
        if not current.available:
            raise VolumeError("Audio output device is unavailable")

        if volume_percent is not None:
            VolumeManager.set_volume(volume_percent)
        elif delta is not None:
            VolumeManager.set_volume(current.volume_percent + delta)

        if is_muted is not None:
            VolumeManager.set_mute(is_muted)

        return VolumeManager.get_volume()

    @staticmethod
    def send_media_key(action: str) -> str:
        """Send Windows media playback virtual key (previous, play_pause, next) via user32."""
        _require_windows()
        vk_map = {
            "next": 0xB0,       # VK_MEDIA_NEXT_TRACK
            "previous": 0xB1,   # VK_MEDIA_PREV_TRACK
            "play_pause": 0xB3, # VK_MEDIA_PLAY_PAUSE
        }
        vk = vk_map.get(action)
        if vk is None:
            raise VolumeError(f"Unsupported media action: {action}")
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        keyeventf_extended = 0x0001
        keyeventf_keyup = 0x0002
        user32.keybd_event(vk, 0, keyeventf_extended, 0)
        user32.keybd_event(vk, 0, keyeventf_extended | keyeventf_keyup, 0)
        return action
