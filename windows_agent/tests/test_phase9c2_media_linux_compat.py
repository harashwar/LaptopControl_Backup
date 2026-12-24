"""Phase 9C.2 Linux media compatibility & lazy PyAV import tests."""

from __future__ import annotations

import base64
import importlib
import sys
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app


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


def test_media_models_imports_without_pyav(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "av", None)
    mod = importlib.import_module("agent.media.media_models")
    assert hasattr(mod, "ScreenshotRequest")


def test_asgi_imports_without_pyav_and_media_returns_501_on_linux(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setitem(sys.modules, "av", None)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("LAPTOPCONTROL_DB_PATH", str(tmp_path / "media_linux.db"))
    monkeypatch.setenv("MONGODB_URI", "")

    runtime = AgentRuntime.create(AgentConfig.from_env())
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Redmi-MediaLinux",
        device_model="23076RN4BI",
        public_key=pub_b64,
        key_fingerprint="fp-ml-1",
        credential_ref="cred-ml-1",
    )
    sess = runtime.session_repo.create(device_id=dev.id, remote_ip="127.0.0.1")
    app = create_app(runtime)

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert (
            client.get(
                "/api/v1/sync/status",
                headers=_signed_headers("GET", "/api/v1/sync/status", dev.id, sess.id, priv),
            ).status_code
            == 200
        )

        r_ss = client.post(
            "/api/v1/media/screenshot",
            headers=_signed_headers("POST", "/api/v1/media/screenshot", dev.id, sess.id, priv),
            json={"format": "jpeg", "quality": 85},
        )
        assert r_ss.status_code == 501

        r_rec = client.post(
            "/api/v1/media/recording/request",
            headers=_signed_headers("POST", "/api/v1/media/recording/request", dev.id, sess.id, priv),
            json={"fps": 15},
        )
        assert r_rec.status_code == 501
