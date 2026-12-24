"""Tests for Phase 3A screen capture, adaptive bitrate, stream approval, and WebSocket streaming."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from PIL import Image

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app
from agent.stream.capture import ScreenCaptureError, ScreenCaptureService
from agent.stream.manager import (
    FRAME_HEADER_STRUCT,
    FRAME_MAGIC,
    AdaptiveBitrateController,
    pack_binary_frame,
)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _make_runtime(tmp_path: Path) -> AgentRuntime:
    return AgentRuntime.create(AgentConfig(db_path=tmp_path / "phase3a_test.db"))


def _seed_device_and_session(runtime: AgentRuntime) -> tuple[str, str, Ed25519PrivateKey]:
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Pixel-3A",
        device_model="Pixel 8",
        public_key=pub_b64,
        key_fingerprint="fp-3a-1",
        credential_ref="cred-3a-1",
    )
    sess = runtime.session_repo.create(device_id=dev.id, remote_ip="192.168.1.50")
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


def test_screen_capture_aspect_ratio_encoding_and_cleanup() -> None:
    svc = ScreenCaptureService(grab_fn=lambda: Image.new("RGB", (1920, 1080), color=(20, 40, 80)))
    try:
        svc.capture_encoded_frame()
        assert False, "Expected ScreenCaptureError when inactive"
    except ScreenCaptureError:
        pass

    svc.start()
    assert svc.is_active is True
    frame = svc.capture_encoded_frame(max_width=1280, max_height=720, quality=70)
    assert frame.width == 1280
    assert frame.height == 720
    assert frame.source_width == 1920
    assert frame.source_height == 1080
    assert len(frame.jpeg_bytes) > 100

    pkt = pack_binary_frame(seq=7, ts_ms=123456789, frame=frame)
    magic, seq, ts_ms, w, h, q = FRAME_HEADER_STRUCT.unpack_from(pkt, 0)
    assert magic == FRAME_MAGIC
    assert seq == 7
    assert ts_ms == 123456789
    assert (w, h, q) == (1280, 720, 70)

    svc.stop()
    assert svc.is_active is False


def test_screen_capture_failure_handling() -> None:
    def broken_grab() -> Image.Image:
        raise RuntimeError("GDI grab failed")

    svc = ScreenCaptureService(grab_fn=broken_grab)
    svc.start()
    try:
        svc.capture_encoded_frame()
        assert False, "Expected ScreenCaptureError"
    except ScreenCaptureError as exc:
        assert "Desktop capture failed" in str(exc)


def test_adaptive_bitrate_controller_degrades_on_backpressure() -> None:
    ctrl = AdaptiveBitrateController(initial_level=2)
    assert ctrl.profile.max_width == 1280
    ctrl.record_sample(in_flight=4, encode_ms=120.0, decode_ms=15.0)
    assert ctrl.level == 1
    assert ctrl.profile.max_width == 1024


def test_stream_approval_rejection_revocation_and_ws_streaming(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    runtime.stream_manager.capture = ScreenCaptureService(
        grab_fn=lambda: Image.new("RGB", (640, 360), color=(10, 120, 200))
    )
    device_id, session_id, priv = _seed_device_and_session(runtime)
    client = TestClient(create_app(runtime))

    # Unauthenticated request rejected
    assert client.post("/api/v1/stream/request").status_code == 401

    # Request stream -> pending_approval
    req_resp = client.post(
        "/api/v1/stream/request",
        headers=_signed_headers("POST", "/api/v1/stream/request", device_id, session_id, priv),
    )
    assert req_resp.status_code == 200
    stream_id = req_resp.json()["stream_id"]
    assert req_resp.json()["status"] == "pending_approval"

    # Reject flow
    runtime.stream_manager.reject_stream(stream_id)
    st_resp = client.get(
        f"/api/v1/stream/{stream_id}/status",
        headers=_signed_headers("GET", f"/api/v1/stream/{stream_id}/status", device_id, session_id, priv),
    )
    assert st_resp.json()["status"] == "rejected"

    # New request -> approve -> stream over /ws/v1/stream
    req2 = client.post(
        "/api/v1/stream/request",
        headers=_signed_headers("POST", "/api/v1/stream/request", device_id, session_id, priv),
    ).json()
    stream_id2 = req2["stream_id"]
    runtime.stream_manager.approve_stream(stream_id2)

    ts = datetime.now(timezone.utc).isoformat()
    sig = _b64(priv.sign(f"STREAM|{stream_id2}|{session_id}|{ts}".encode("utf-8")))
    ws_url = f"/ws/v1/stream?stream_id={stream_id2}&device_id={device_id}&session_id={session_id}&ts={quote(ts)}&sig={quote(sig)}"

    with client.websocket_connect(ws_url) as ws:
        pkt = ws.receive_bytes()
        magic, seq, _, w, h, _ = FRAME_HEADER_STRUCT.unpack_from(pkt, 0)
        assert magic == FRAME_MAGIC
        assert seq == 1
        assert (w, h) == (640, 360)
        ws.send_json({"ack_seq": 1, "decode_ms": 5})
        ws.send_json({"action": "stop"})

    assert runtime.stream_manager.capture.is_active is False

    # Stop on device revocation / session end
    req3 = client.post(
        "/api/v1/stream/request",
        headers=_signed_headers("POST", "/api/v1/stream/request", device_id, session_id, priv),
    ).json()
    stream_id3 = req3["stream_id"]
    runtime.stream_manager.approve_stream(stream_id3)
    runtime.stream_manager.stop_for_ws_session(session_id, reason="Disconnected")
    assert runtime.stream_manager.get_session(stream_id3).status == "stopped"
