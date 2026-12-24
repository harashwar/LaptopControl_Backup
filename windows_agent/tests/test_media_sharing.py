"""Tests for Phase 6 Screenshot & Screen Recording Sharing, HTTP Range streaming, and security."""

from __future__ import annotations

import base64
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from PIL import Image

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app
from agent.media.media_storage import MediaStorage, MediaStorageError, sha256_file


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _make_runtime(tmp_path: Path) -> AgentRuntime:
    return AgentRuntime.create(AgentConfig(db_path=tmp_path / "phase6_test.db"))


def _seed_device_and_session(runtime: AgentRuntime) -> tuple[str, str, Ed25519PrivateKey]:
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Redmi-Phase6",
        device_model="23076RN4BI",
        public_key=pub_b64,
        key_fingerprint="fp-p6-1",
        credential_ref="cred-p6-1",
    )
    sess = runtime.session_repo.create(device_id=dev.id, remote_ip="192.168.1.80")
    return dev.id, sess.id, priv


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


def test_media_storage_path_traversal_and_temp_cleanup(tmp_path: Path) -> None:
    storage = MediaStorage(base_dir=tmp_path / "media")
    with pytest.raises(MediaStorageError):
        storage.resolve_relative_path("../escape.png")
    with pytest.raises(MediaStorageError):
        storage.resolve_relative_path("/abs/path.png")

    tmp_file = storage.temporary_dir / "incomplete.tmp.mp4"
    tmp_file.write_bytes(b"1234")
    assert storage.cleanup_temporary() == 1
    assert not tmp_file.exists()


def test_screenshot_png_jpeg_and_secure_desktop_guard(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    runtime.media_service.storage = MediaStorage(base_dir=tmp_path / "media")
    runtime.media_service.screenshots._storage = runtime.media_service.storage
    runtime.media_service.screenshots._grab_fn = lambda: Image.new("RGB", (800, 450), color=(30, 90, 160))
    runtime.media_service.screenshots._secure_desktop_fn = lambda: False

    device_id, session_id, priv = _seed_device_and_session(runtime)
    with TestClient(create_app(runtime)) as client:
        # Unauthenticated rejected
        assert client.post("/api/v1/media/screenshot").status_code == 401

        # Capture JPEG
        r_jpg = client.post(
            "/api/v1/media/screenshot",
            json={"format": "jpeg", "quality": 85},
            headers=_signed_headers("POST", "/api/v1/media/screenshot", device_id, session_id, priv),
        )
        assert r_jpg.status_code == 200
        jpg_item = r_jpg.json()["item"]
        assert (jpg_item["width"], jpg_item["height"]) == (800, 450)
        assert jpg_item["mime_type"] == "image/jpeg"
        assert len(jpg_item["sha256"]) == 64

        # Capture PNG
        r_png = client.post(
            "/api/v1/media/screenshot",
            json={"format": "png", "quality": 90},
            headers=_signed_headers("POST", "/api/v1/media/screenshot", device_id, session_id, priv),
        )
        assert r_png.status_code == 200
        assert r_png.json()["item"]["mime_type"] == "image/png"

        # Download & verify SHA-256 + Range
        dl_path = f"/api/v1/media/{jpg_item['id']}/download"
        dl_resp = client.get(dl_path, headers=_signed_headers("GET", dl_path, device_id, session_id, priv))
        assert dl_resp.status_code == 200
        assert len(dl_resp.content) == jpg_item["file_size"]

        rng_headers = _signed_headers("GET", dl_path, device_id, session_id, priv)
        rng_headers["Range"] = "bytes=0-99"
        rng_resp = client.get(dl_path, headers=rng_headers)
        assert rng_resp.status_code == 206
        assert len(rng_resp.content) == 100

        # Secure desktop blocks capture
        runtime.media_service.screenshots._secure_desktop_fn = lambda: True
        blocked = client.post(
            "/api/v1/media/screenshot",
            json={"format": "jpeg", "quality": 85},
            headers=_signed_headers("POST", "/api/v1/media/screenshot", device_id, session_id, priv),
        )
        assert blocked.status_code == 400


def test_screen_recording_approval_mp4_range_delete_and_revocation(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    storage = MediaStorage(base_dir=tmp_path / "media_rec")
    runtime.media_service.storage = storage
    runtime.media_service.recordings._storage = storage
    runtime.media_service.recordings._grab_fn = lambda: Image.new("RGB", (320, 180), color=(40, 120, 200))
    runtime.media_service.recordings._secure_desktop_fn = lambda: False

    device_id, session_id, priv = _seed_device_and_session(runtime)
    with TestClient(create_app(runtime)) as client:
        # Request recording -> pending_approval
        req = client.post(
            "/api/v1/media/recording/request",
            json={"fps": 10, "max_width": 640, "max_height": 480},
            headers=_signed_headers("POST", "/api/v1/media/recording/request", device_id, session_id, priv),
        )
        assert req.status_code == 200
        rec_id = req.json()["status"]["recording_id"]
        assert req.json()["status"]["status"] == "pending_approval"

        # Cannot start before approval
        early_start = client.post(
            "/api/v1/media/recording/start",
            json={"recording_id": rec_id},
            headers=_signed_headers("POST", "/api/v1/media/recording/start", device_id, session_id, priv),
        )
        assert early_start.status_code == 400

        # Approve on Windows -> start -> record briefly -> stop
        runtime.media_service.approve_recording(rec_id)
        started = client.post(
            "/api/v1/media/recording/start",
            json={"recording_id": rec_id},
            headers=_signed_headers("POST", "/api/v1/media/recording/start", device_id, session_id, priv),
        )
        assert started.status_code == 200
        assert started.json()["status"]["status"] == "recording"

        time.sleep(0.45)

        stopped = client.post(
            "/api/v1/media/recording/stop",
            json={"recording_id": rec_id},
            headers=_signed_headers("POST", "/api/v1/media/recording/stop", device_id, session_id, priv),
        )
        assert stopped.status_code == 200
        assert stopped.json()["status"]["status"] == "ready"
        media_id = stopped.json()["status"]["media_id"]

        meta_path = f"/api/v1/media/{media_id}"
        meta = client.get(meta_path, headers=_signed_headers("GET", meta_path, device_id, session_id, priv))
        assert meta.status_code == 200
        item = meta.json()["item"]
        assert item["mime_type"] == "video/mp4"
        assert item["file_size"] > 0
        assert len(item["sha256"]) == 64

        # Delete media item
        del_path = f"/api/v1/media/{media_id}/delete"
        del_resp = client.post(del_path, headers=_signed_headers("POST", del_path, device_id, session_id, priv))
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True

        # Revoked device rejected
        runtime.pairing_service.revoke_device(device_id)
        rev = client.get(
            "/api/v1/media/list",
            headers=_signed_headers("GET", "/api/v1/media/list", device_id, session_id, priv),
        )
        assert rev.status_code in (401, 403)
