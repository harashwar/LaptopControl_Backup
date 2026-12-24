"""Phase 9D.2 Production MongoDB Authentication Storage Tests."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app
from agent.database.mongo_client import MongoDatabaseManager
from tests.test_phase8_sync_and_render import _FakeMongoClient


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


def test_render_mongodb_auth_device_session_revocation_and_sync(tmp_path: Path) -> None:
    fake_client = _FakeMongoClient()
    mgr = MongoDatabaseManager(uri="mongodb+srv://mock", db_name="laptopcontrol", client=fake_client)
    cfg = AgentConfig(
        db_path=tmp_path / "ephemeral_render.db",
        environment="production",
        db_backend="mongodb",
        mongodb_uri="mongodb+srv://mock",
        mongodb_db_name="laptopcontrol",
    )
    runtime = AgentRuntime.create(cfg, mongo_manager=mgr)

    # Create device & active session in MongoDB (NOT in SQLite)
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Redmi-Prod",
        device_model="23076RN4BI",
        public_key=pub_b64,
        key_fingerprint="fp-prod-9d2",
        credential_ref="cred-prod-9d2",
    )
    sess = runtime.session_repo.create(device_id=dev.id, remote_ip="10.10.0.1")

    # Confirm SQLite has 0 devices (Render ephemeral DB is empty)
    assert runtime.db.query_one("SELECT COUNT(*) AS cnt FROM devices")["cnt"] == 0

    app = create_app(runtime)
    with TestClient(app) as client:
        # 1. Valid Ed25519 request authenticates against MongoDB
        r_st = client.get(
            "/api/v1/sync/status",
            headers=_signed_headers("GET", "/api/v1/sync/status", dev.id, sess.id, priv),
        )
        assert r_st.status_code == 200
        assert r_st.json()["database_backend"] == "mongodb"

        # 2. Invalid signature rejected with 401
        bad_hdrs = _signed_headers("GET", "/api/v1/sync/status", dev.id, sess.id, priv)
        bad_hdrs["X-Signature"] = _b64(b"bad-sig" * 8)
        assert client.get("/api/v1/sync/status", headers=bad_hdrs).status_code == 401

        # 3. Closed session rejected with 401
        runtime.session_repo.close(sess.id)
        assert (
            client.get(
                "/api/v1/sync/status",
                headers=_signed_headers("GET", "/api/v1/sync/status", dev.id, sess.id, priv),
            ).status_code
            == 401
        )

        # 4. Revoked device rejected with 403
        sess2 = runtime.session_repo.create(device_id=dev.id, remote_ip="10.10.0.2")
        runtime.device_repo.revoke(dev.id)
        assert (
            client.get(
                "/api/v1/sync/status",
                headers=_signed_headers("GET", "/api/v1/sync/status", dev.id, sess2.id, priv),
            ).status_code
            == 403
        )
