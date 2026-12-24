"""Automated tests for SQLite persistence, pairing lifecycle, and device revocation."""

from __future__ import annotations

import base64
import time
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime
from agent.pairing.service import PairingError


def _make_ed25519_client() -> tuple[Ed25519PrivateKey, str]:
    priv = Ed25519PrivateKey.generate()
    pub_raw = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return priv, base64.b64encode(pub_raw).decode("ascii")


def _sign(priv: Ed25519PrivateKey, msg: str) -> str:
    return base64.b64encode(priv.sign(msg.encode("utf-8"))).decode("ascii")


@pytest.fixture()
def runtime(tmp_path) -> AgentRuntime:
    cfg = AgentConfig(db_path=tmp_path / "test.db", pairing_ttl_seconds=60)
    rt = AgentRuntime.create(cfg)
    yield rt
    rt.db.close()


def test_database_tables_and_persistence(runtime: AgentRuntime) -> None:
    tables = {
        row[0]
        for row in runtime.db.query_all(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert {
        "schema_migrations",
        "devices",
        "pairing_requests",
        "sessions",
        "settings",
        "connection_events",
    }.issubset(tables)

    runtime.settings_repo.set("theme", "dark")
    assert runtime.settings_repo.get("theme") == "dark"


def test_pairing_generation_approval_and_replay_protection(runtime: AgentRuntime) -> None:
    priv, pub_b64 = _make_ed25519_client()
    bundle = runtime.pairing_service.create_pairing_challenge(host_override="127.0.0.1")
    assert bundle.qr_payload["pairing_id"] == bundle.pairing_id
    assert bundle.qr_payload["challenge"] == bundle.challenge

    req = runtime.pairing_service.submit_pairing_request(
        pairing_id=bundle.pairing_id,
        challenge=bundle.challenge,
        device_name="Pixel 8",
        device_model="Google Pixel 8",
        public_key=pub_b64,
        proof=_sign(priv, bundle.challenge),
        remote_ip="192.168.1.20",
    )
    assert req.status == "awaiting_confirmation"

    # Replay attempt must fail
    with pytest.raises(PairingError) as exc_info:
        runtime.pairing_service.submit_pairing_request(
            pairing_id=bundle.pairing_id,
            challenge=bundle.challenge,
            device_name="Pixel 8",
            device_model="Google Pixel 8",
            public_key=pub_b64,
            proof=_sign(priv, bundle.challenge),
        )
    assert exc_info.value.status_code == 409

    device = runtime.pairing_service.approve_pairing(bundle.pairing_id)
    assert device.status == "active"
    assert device.public_key == pub_b64
    assert device.credential_ref.startswith("ed25519_pub:")


def test_pairing_expiration(tmp_path) -> None:
    cfg = AgentConfig(db_path=tmp_path / "exp.db", pairing_ttl_seconds=1)
    rt = AgentRuntime.create(cfg)
    try:
        priv, pub_b64 = _make_ed25519_client()
        bundle = rt.pairing_service.create_pairing_challenge(host_override="127.0.0.1")

        # Force expiration in DB
        past = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
        with rt.db.transaction() as conn:
            conn.execute(
                "UPDATE pairing_requests SET expires_at = ? WHERE id = ?",
                (past, bundle.pairing_id),
            )

        with pytest.raises(PairingError) as exc_info:
            rt.pairing_service.submit_pairing_request(
                pairing_id=bundle.pairing_id,
                challenge=bundle.challenge,
                device_name="Pixel",
                device_model=None,
                public_key=pub_b64,
                proof=_sign(priv, bundle.challenge),
            )
        assert exc_info.value.status_code == 410
        assert rt.pairing_service.get_pairing_status(bundle.pairing_id).status == "expired"
    finally:
        rt.db.close()


def test_invalid_pairing_attempts(runtime: AgentRuntime) -> None:
    priv, pub_b64 = _make_ed25519_client()
    bundle = runtime.pairing_service.create_pairing_challenge(host_override="127.0.0.1")

    # Wrong challenge
    with pytest.raises(PairingError) as exc1:
        runtime.pairing_service.submit_pairing_request(
            pairing_id=bundle.pairing_id,
            challenge="wrong-challenge",
            device_name="Pixel",
            device_model=None,
            public_key=pub_b64,
            proof=_sign(priv, "wrong-challenge"),
        )
    assert exc1.value.code == "INVALID_CHALLENGE"

    # Invalid Ed25519 proof
    with pytest.raises(PairingError) as exc2:
        runtime.pairing_service.submit_pairing_request(
            pairing_id=bundle.pairing_id,
            challenge=bundle.challenge,
            device_name="Pixel",
            device_model=None,
            public_key=pub_b64,
            proof=_sign(priv, "signed-something-else"),
        )
    assert exc2.value.code == "INVALID_PROOF"

    # Malformed public key
    with pytest.raises(PairingError) as exc3:
        runtime.pairing_service.submit_pairing_request(
            pairing_id=bundle.pairing_id,
            challenge=bundle.challenge,
            device_name="Pixel",
            device_model=None,
            public_key="not-valid-base64!!!",
            proof=_sign(priv, bundle.challenge),
        )
    assert exc3.value.code == "INVALID_PUBLIC_KEY"
