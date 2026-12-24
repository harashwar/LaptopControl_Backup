"""Tests for Phase 7 Laptop System Info, Storage, Power, and Volume Controls."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app
from agent.system_control.system_models import VolumeStatus


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _signed_headers(
    method: str,
    path: str,
    device_id: str,
    session_id: str,
    priv: Ed25519PrivateKey,
) -> dict[str, str]:
    ts = datetime.now(timezone.utc).isoformat()
    msg = f"{method}|{path}|{ts}|{session_id}".encode("utf-8")
    return {
        "X-Device-Id": device_id,
        "X-Session-Id": session_id,
        "X-Timestamp": ts,
        "X-Signature": _b64(priv.sign(msg)),
    }


def test_system_info_storage_power_and_volume_api(tmp_path: Path, monkeypatch) -> None:
    runtime = AgentRuntime.create(AgentConfig(db_path=tmp_path / "phase7_sys.db"))
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Redmi-Sys",
        device_model="23076RN4BI",
        public_key=pub_b64,
        key_fingerprint="fp-sys-1",
        credential_ref="cred-sys-1",
    )
    sess = runtime.session_repo.create(device_id=dev.id, remote_ip="192.168.1.91")

    # Mock VolumeManager.update_volume and send_media_key so tests don't alter host audio/media
    monkeypatch.setattr(
        "agent.system_control.system_service.VolumeManager.update_volume",
        lambda *, volume_percent=None, delta=None, is_muted=None: VolumeStatus(
            volume_percent=volume_percent if volume_percent is not None else 45,
            is_muted=bool(is_muted) if is_muted is not None else False,
            available=True,
        ),
    )
    monkeypatch.setattr(
        "agent.system_control.system_service.VolumeManager.send_media_key",
        lambda action: action,
    )

    app = create_app(runtime)
    with TestClient(app) as client:
        r_info = client.get(
            "/api/v1/system/info",
            headers=_signed_headers("GET", "/api/v1/system/info", dev.id, sess.id, priv),
        )
        assert r_info.status_code == 200
        body = r_info.json()
        assert body["device_name"]
        assert len(body["storage"]["drives"]) >= 1
        assert "status_text" in body["power"]
        assert "volume_percent" in body["volume"]

        r_vol = client.post(
            "/api/v1/system/volume",
            headers=_signed_headers("POST", "/api/v1/system/volume", dev.id, sess.id, priv),
            json={"volume_percent": 55, "is_muted": False},
        )
        assert r_vol.status_code == 200
        assert r_vol.json()["volume_percent"] == 55
        assert r_vol.json()["is_muted"] is False

        for action in ("previous", "play_pause", "next"):
            r_media = client.post(
                "/api/v1/system/media",
                headers=_signed_headers("POST", "/api/v1/system/media", dev.id, sess.id, priv),
                json={"action": action},
            )
            assert r_media.status_code == 200
            assert r_media.json()["action"] == action

        # Unauthenticated request must fail
        r_unauth = client.get("/api/v1/system/info")
        assert r_unauth.status_code == 401
