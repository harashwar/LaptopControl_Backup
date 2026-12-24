"""Automated tests for REST pairing endpoints, WebSocket auth, validation, sessions, and reconnection."""

from __future__ import annotations

import base64
import uuid
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app


def _make_client_keys() -> tuple[Ed25519PrivateKey, str]:
    priv = Ed25519PrivateKey.generate()
    pub_raw = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return priv, base64.b64encode(pub_raw).decode("ascii")


def _sign(priv: Ed25519PrivateKey, msg: str) -> str:
    return base64.b64encode(priv.sign(msg.encode("utf-8"))).decode("ascii")


def _envelope(msg_type: str, payload: dict | None = None, session_id: str | None = None) -> dict:
    return {
        "type": msg_type,
        "version": "1.0.0",
        "message_id": str(uuid.uuid4()),
        "session_id": session_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "payload": payload or {},
        "error": None,
    }


@pytest.fixture()
def env(tmp_path):
    cfg = AgentConfig(
        db_path=tmp_path / "ws_test.db",
        pair_rate_limit_requests=5,
        pair_rate_limit_window_seconds=60,
    )
    rt = AgentRuntime.create(cfg)
    app = create_app(rt)
    client = TestClient(app)
    yield rt, client
    rt.db.close()


def _pair_device_via_http(rt: AgentRuntime, client: TestClient) -> tuple[str, Ed25519PrivateKey]:
    priv, pub_b64 = _make_client_keys()
    bundle = rt.pairing_service.create_pairing_challenge(host_override="127.0.0.1")

    resp = client.post(
        "/api/v1/pair/request",
        json={
            "pairing_id": bundle.pairing_id,
            "challenge": bundle.challenge,
            "device_name": "Test Phone",
            "device_model": "Pixel",
            "public_key": pub_b64,
            "proof": _sign(priv, bundle.challenge),
        },
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "awaiting_confirmation"

    device = rt.pairing_service.approve_pairing(bundle.pairing_id)
    status_resp = client.get(f"/api/v1/pair/status/{bundle.pairing_id}")
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "approved"
    assert status_resp.json()["device_id"] == device.id
    return device.id, priv


def test_health_endpoint(env) -> None:
    _, client = env
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert resp.json()["protocol_version"] == "1.0.0"


def test_websocket_auth_status_session_and_reconnect(env) -> None:
    rt, client = env
    device_id, priv = _pair_device_via_http(rt, client)

    # First connection
    with client.websocket_connect("/ws/v1") as ws:
        challenge = ws.receive_json()
        assert challenge["type"] == "auth.challenge"
        nonce = challenge["payload"]["nonce"]

        ws.send_json(
            _envelope(
                "auth.response",
                payload={
                    "device_id": device_id,
                    "nonce": nonce,
                    "signature": _sign(priv, f"{nonce}|{device_id}"),
                },
            )
        )
        ok = ws.receive_json()
        assert ok["type"] == "auth.ok"
        session_id = ok["session_id"]
        assert session_id is not None

        # Request system status
        ws.send_json(_envelope("system.status.get", session_id=session_id))
        status_msg = ws.receive_json()
        assert status_msg["type"] == "system.status"
        assert "device_name" in status_msg["payload"]
        assert "windows_version" in status_msg["payload"]
        assert "agent_version" in status_msg["payload"]

        # Unsupported message type returns safe error
        ws.send_json(_envelope("terminal.exec", session_id=session_id))
        err_msg = ws.receive_json()
        assert err_msg["type"] == "error"
        assert err_msg["error"]["code"] == "UNSUPPORTED_MESSAGE_TYPE"

        # Clean session close
        ws.send_json(_envelope("session.close", session_id=session_id))
        closed = ws.receive_json()
        assert closed["type"] == "session.closed"

    sess_rec = rt.session_repo.get_by_id(session_id)
    assert sess_rec is not None
    assert sess_rec.status == "closed"

    # Reconnect behavior: device opens a new authenticated session
    with client.websocket_connect("/ws/v1") as ws2:
        ch2 = ws2.receive_json()
        nonce2 = ch2["payload"]["nonce"]
        ws2.send_json(
            _envelope(
                "auth.response",
                payload={
                    "device_id": device_id,
                    "nonce": nonce2,
                    "signature": _sign(priv, f"{nonce2}|{device_id}"),
                },
            )
        )
        ok2 = ws2.receive_json()
        assert ok2["type"] == "auth.ok"
        assert ok2["session_id"] != session_id


def test_websocket_rejects_invalid_signature_and_revoked_device(env) -> None:
    rt, client = env
    device_id, priv = _pair_device_via_http(rt, client)

    # Wrong signature
    with client.websocket_connect("/ws/v1") as ws:
        ch = ws.receive_json()
        ws.send_json(
            _envelope(
                "auth.response",
                payload={
                    "device_id": device_id,
                    "nonce": ch["payload"]["nonce"],
                    "signature": _sign(priv, "wrong-payload"),
                },
            )
        )
        err = ws.receive_json()
        assert err["type"] == "auth.error"
        assert err["error"]["code"] == "AUTH_FAILED"

    # Revoke device and ensure future auth fails
    assert rt.pairing_service.revoke_device(device_id) is True
    with client.websocket_connect("/ws/v1") as ws:
        ch = ws.receive_json()
        nonce = ch["payload"]["nonce"]
        ws.send_json(
            _envelope(
                "auth.response",
                payload={
                    "device_id": device_id,
                    "nonce": nonce,
                    "signature": _sign(priv, f"{nonce}|{device_id}"),
                },
            )
        )
        err = ws.receive_json()
        assert err["type"] == "auth.error"
        assert err["error"]["code"] == "AUTH_FAILED"


def test_message_validation_rejects_bad_version(env) -> None:
    rt, client = env
    device_id, priv = _pair_device_via_http(rt, client)

    with client.websocket_connect("/ws/v1") as ws:
        ch = ws.receive_json()
        nonce = ch["payload"]["nonce"]
        ws.send_json(
            _envelope(
                "auth.response",
                payload={
                    "device_id": device_id,
                    "nonce": nonce,
                    "signature": _sign(priv, f"{nonce}|{device_id}"),
                },
            )
        )
        ok = ws.receive_json()
        assert ok["type"] == "auth.ok"

        bad_msg = _envelope("ping", session_id=ok["session_id"])
        bad_msg["version"] = "9.9.9"
        ws.send_json(bad_msg)
        err = ws.receive_json()
        assert err["type"] == "error"
        assert err["error"]["code"] == "INVALID_MESSAGE"


def test_pairing_rate_limiting(env) -> None:
    _, client = env
    for _ in range(5):
        client.post(
            "/api/v1/pair/request",
            json={
                "pairing_id": "missing",
                "challenge": "abc",
                "device_name": "Phone",
                "public_key": "abc",
                "proof": "abc",
            },
        )
    limited = client.post(
        "/api/v1/pair/request",
        json={
            "pairing_id": "missing",
            "challenge": "abc",
            "device_name": "Phone",
            "public_key": "abc",
            "proof": "abc",
        },
    )
    assert limited.status_code == 429
    assert limited.headers.get("retry-after") == "10"


def test_pairing_status_polling_has_independent_rate_limit(env) -> None:
    rt, client = env
    bundle = rt.pairing_service.create_pairing_challenge(host_override="127.0.0.1")
    for _ in range(25):
        resp = client.get(f"/api/v1/pair/status/{bundle.pairing_id}")
        assert resp.status_code == 200
        assert resp.json()["status"] == "pending"
