"""Phase 9C.1 Linux compatibility & headless ASGI startup tests."""

from __future__ import annotations

import base64
import ctypes
import importlib
import sys
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app
from agent.system_control.volume_manager import VolumeManager, _GUID


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _signed_headers(
    method: str, path: str, device_id: str, session_id: str, priv: Ed25519PrivateKey
) -> dict[str, str]:
    ts = datetime.now(timezone.utc).isoformat()
    msg = f"{method}|{path}|{ts}|{session_id}".encode("utf-8")
    return {
        "X-Device-Id": device_id,
        "X-Session-Id": session_id,
        "X-Timestamp": ts,
        "X-Signature": _b64(priv.sign(msg)),
    }


def test_guid_structure_is_fixed_16_bytes() -> None:
    assert ctypes.sizeof(_GUID) == 16


def test_system_models_imports_without_volume_manager() -> None:
    # Ensure importing system_models does not trigger COM/GUID setup
    mod = importlib.import_module("agent.system_control.system_models")
    assert hasattr(mod, "VolumeStatus")


def test_linux_platform_returns_501_for_hardware_controls_and_keeps_health_sync(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("LAPTOPCONTROL_DB_PATH", str(tmp_path / "linux_compat.db"))
    monkeypatch.setenv("MONGODB_URI", "")

    # get_volume degrades gracefully on Linux
    vol = VolumeManager.get_volume()
    assert vol.available is False

    runtime = AgentRuntime.create(AgentConfig.from_env())
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Redmi-LinuxTest",
        device_model="23076RN4BI",
        public_key=pub_b64,
        key_fingerprint="fp-linux-1",
        credential_ref="cred-linux-1",
    )
    sess = runtime.session_repo.create(device_id=dev.id, remote_ip="127.0.0.1")
    app = create_app(runtime)

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        r_sync = client.get(
            "/api/v1/sync/status",
            headers=_signed_headers("GET", "/api/v1/sync/status", dev.id, sess.id, priv),
        )
        assert r_sync.status_code == 200

        r_vol = client.post(
            "/api/v1/system/volume",
            headers=_signed_headers("POST", "/api/v1/system/volume", dev.id, sess.id, priv),
            json={"volume_percent": 50},
        )
        assert r_vol.status_code == 501

        r_media = client.post(
            "/api/v1/system/media",
            headers=_signed_headers("POST", "/api/v1/system/media", dev.id, sess.id, priv),
            json={"action": "play_pause"},
        )
        assert r_media.status_code == 501
