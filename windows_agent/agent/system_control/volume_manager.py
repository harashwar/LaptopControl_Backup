"""Windows Core Audio master volume controller via Win32 COM (ctypes, no shell)."""

from __future__ import annotations

import ctypes
from ctypes import POINTER, Structure, byref, c_float, c_int, c_uint, c_void_p, wintypes

from agent.system_control.system_models import VolumeStatus


class VolumeError(Exception):
    """Raised when Windows master audio endpoint cannot be queried or adjusted."""


class _GUID(Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(s: str) -> _GUID:
    import uuid

    u = uuid.UUID(s)
    b = u.bytes_le
    return _GUID.from_buffer_copy(b)


_CLSID_MMDeviceEnumerator = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
_IID_IMMDeviceEnumerator = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
_IID_IAudioEndpointVolume = _guid("5CDF2C82-841E-4546-9722-0CF74078229A")
_CLSCTX_ALL = 23  # INPROC_SERVER | INPROC_HANDLER | LOCAL_SERVER
_E_RENDER = 0
_E_MULTIMEDIA = 1


def _com_call(obj_ptr: c_void_p, vtable_index: int, restype, argtypes, *args):
    vtable = ctypes.cast(obj_ptr, POINTER(POINTER(c_void_p))).contents
    fn_type = ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)
    fn = fn_type(vtable[vtable_index])
    return fn(obj_ptr, *args)


class _EndpointHandle:
    """Context manager acquiring COM IAudioEndpointVolume for the default render device."""

    def __init__(self) -> None:
        self._ole32 = ctypes.windll.ole32
        self._co_init = False
        self._enumerator = c_void_p()
        self._device = c_void_p()
        self._volume = c_void_p()

    def __enter__(self) -> c_void_p:
        hr = self._ole32.CoInitialize(None)
        if hr in (0, 1):
            self._co_init = True

        hr = self._ole32.CoCreateInstance(
            byref(_CLSID_MMDeviceEnumerator),
            None,
            _CLSCTX_ALL,
            byref(_IID_IMMDeviceEnumerator),
            byref(self._enumerator),
        )
        if hr != 0 or not self._enumerator.value:
            raise VolumeError(f"CoCreateInstance(MMDeviceEnumerator) failed: 0x{hr & 0xFFFFFFFF:08X}")

        # IMMDeviceEnumerator::GetDefaultAudioEndpoint = index 4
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

        # IMMDevice::Activate = index 3
        hr = _com_call(
            self._device,
            3,
            ctypes.c_long,
            [POINTER(_GUID), wintypes.DWORD, c_void_p, POINTER(c_void_p)],
            byref(_IID_IAudioEndpointVolume),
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
                    _com_call(ptr, 2, c_uint, [])  # IUnknown::Release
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
        try:
            with _EndpointHandle() as vol:
                scalar = c_float()
                muted = wintypes.BOOL()
                # IAudioEndpointVolume::GetMasterVolumeLevelScalar = index 9
                hr1 = _com_call(vol, 9, ctypes.c_long, [POINTER(c_float)], byref(scalar))
                # IAudioEndpointVolume::GetMute = index 15
                hr2 = _com_call(vol, 15, ctypes.c_long, [POINTER(wintypes.BOOL)], byref(muted))
                if hr1 != 0 or hr2 != 0:
                    raise VolumeError("Failed to query master audio volume")
                pct = max(0, min(100, int(round(scalar.value * 100.0))))
                return VolumeStatus(volume_percent=pct, is_muted=bool(muted.value), available=True)
        except VolumeError:
            return VolumeStatus(volume_percent=0, is_muted=False, available=False)

    @staticmethod
    def set_volume(volume_percent: int) -> VolumeStatus:
        clamped = max(0, min(100, int(volume_percent)))
        with _EndpointHandle() as vol:
            scalar = c_float(clamped / 100.0)
            # IAudioEndpointVolume::SetMasterVolumeLevelScalar = index 7
            hr = _com_call(vol, 7, ctypes.c_long, [c_float, c_void_p], scalar, None)
            if hr != 0:
                raise VolumeError(f"SetMasterVolumeLevelScalar failed: 0x{hr & 0xFFFFFFFF:08X}")
        return VolumeManager.get_volume()

    @staticmethod
    def set_mute(is_muted: bool) -> VolumeStatus:
        with _EndpointHandle() as vol:
            # IAudioEndpointVolume::SetMute = index 14
            hr = _com_call(vol, 14, ctypes.c_long, [wintypes.BOOL, c_void_p], wintypes.BOOL(is_muted), None)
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
        vk_map = {
            "next": 0xB0,       # VK_MEDIA_NEXT_TRACK
            "previous": 0xB1,   # VK_MEDIA_PREV_TRACK
            "play_pause": 0xB3, # VK_MEDIA_PLAY_PAUSE
        }
        vk = vk_map.get(action)
        if vk is None:
            raise VolumeError(f"Unsupported media action: {action}")
        user32 = ctypes.windll.user32
        keyeventf_extended = 0x0001
        keyeventf_keyup = 0x0002
        user32.keybd_event(vk, 0, keyeventf_extended, 0)
        user32.keybd_event(vk, 0, keyeventf_extended | keyeventf_keyup, 0)
        return action
