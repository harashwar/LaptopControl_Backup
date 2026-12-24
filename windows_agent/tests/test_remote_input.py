"""Tests for Phase 3B remote mouse & touch input controller, protocol, and security."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from pydantic import ValidationError

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app
from agent.input.input_controller import InputController
from agent.input.input_models import InputEventMessage


class FakeMouseDriver:
    def __init__(self, width: int = 1920, height: int = 1080, secure: bool = False) -> None:
        self.width = width
        self.height = height
        self.secure = secure
        self.pos = (500, 500)
        self.events: list[tuple] = []

    def get_screen_size(self) -> tuple[int, int]:
        return (self.width, self.height)

    def get_cursor_pos(self) -> tuple[int, int]:
        return self.pos

    def is_secure_desktop(self) -> bool:
        return self.secure

    def move_abs(self, px: int, py: int) -> None:
        self.pos = (px, py)
        self.events.append(("move", px, py))

    def button_down(self, button: str) -> None:
        self.events.append(("down", button))

    def button_up(self, button: str) -> None:
        self.events.append(("up", button))

    def scroll_vertical(self, wheel_delta: int) -> None:
        self.events.append(("scroll", wheel_delta))

    def scroll_horizontal(self, wheel_delta: int) -> None:
        self.events.append(("hscroll", wheel_delta))


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _make_runtime(tmp_path: Path, driver: FakeMouseDriver) -> AgentRuntime:
    rt = AgentRuntime.create(AgentConfig(db_path=tmp_path / "phase3b_test.db"))
    rt.input_manager.controller = InputController(driver=driver)
    return rt


def _seed_device(runtime: AgentRuntime) -> tuple[str, str, Ed25519PrivateKey]:
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Pixel-3B",
        device_model="Pixel 8",
        public_key=pub_b64,
        key_fingerprint="fp-3b-1",
        credential_ref="cred-3b-1",
    )
    sess = runtime.session_repo.create(device_id=dev.id, remote_ip="192.168.1.50")
    return dev.id, sess.id, priv


def _signed_headers(method: str, path: str, device_id: str, session_id: str, priv: Ed25519PrivateKey) -> dict[str, str]:
    ts = datetime.now(timezone.utc).isoformat()
    msg = f"{method}|{path}|{ts}|{session_id}".encode("utf-8")
    return {
        "X-Device-Id": device_id,
        "X-Session-Id": session_id,
        "X-Timestamp": ts,
        "X-Signature": _b64(priv.sign(msg)),
    }


def test_input_controller_clamping_drag_and_release_all() -> None:
    drv = FakeMouseDriver(width=1920, height=1080)
    ctrl = InputController(driver=drv)

    assert ctrl.move_normalized(0.5, 0.5) == (960, 540)
    assert ctrl.move_normalized(2.0, -1.0) == (1919, 0)
    assert ctrl.move_relative(-0.5, 0.25) == (959, 270)

    # Drag & drop + held button cleanup
    ctrl.button_down("left")
    assert ctrl.held_buttons == {"left"}
    ctrl.move_relative(0.1, 0.1)
    ctrl.release_all()
    assert ctrl.held_buttons == set()
    assert ("up", "left") in drv.events

    ctrl.scroll(2.0)
    assert ("scroll", 240) in drv.events

    ctrl.click("middle")
    assert ("down", "middle") in drv.events
    assert ("up", "middle") in drv.events

    ctrl.scroll(scroll_dy=0.0, scroll_dx=1.5)
    assert ("hscroll", 180) in drv.events


def test_input_controller_blocks_secure_desktop() -> None:
    drv = FakeMouseDriver(secure=True)
    ctrl = InputController(driver=drv)
    try:
        ctrl.move_normalized(0.5, 0.5)
        assert False, "Expected PermissionError on secure desktop"
    except PermissionError:
        pass


def test_input_protocol_rejects_keyboard_and_extra_fields() -> None:
    try:
        InputEventMessage.model_validate({"type": "key_press", "key": "a"})
        assert False, "Keyboard events must be rejected in Phase 3B"
    except ValidationError:
        pass

    try:
        InputEventMessage.model_validate({"type": "click", "button": "left", "extra_field": 1})
        assert False, "Extra fields must be rejected"
    except ValidationError:
        pass


def test_input_ws_auth_approval_execution_and_revocation(tmp_path: Path) -> None:
    drv = FakeMouseDriver()
    runtime = _make_runtime(tmp_path, drv)
    device_id, session_id, priv = _seed_device(runtime)
    client = TestClient(create_app(runtime))

    # Unauthenticated rejected
    assert client.post("/api/v1/input/request").status_code == 401

    # Request control -> pending_approval
    req = client.post(
        "/api/v1/input/request",
        headers=_signed_headers("POST", "/api/v1/input/request", device_id, session_id, priv),
    )
    assert req.status_code == 200
    cid = req.json()["control_id"]
    assert req.json()["status"] == "pending_approval"

    # Duplicate request rejected
    dup = client.post(
        "/api/v1/input/request",
        headers=_signed_headers("POST", "/api/v1/input/request", device_id, session_id, priv),
    )
    assert dup.status_code == 409

    # Reject flow
    runtime.input_manager.reject_control(cid)
    st = client.get(
        f"/api/v1/input/{cid}/status",
        headers=_signed_headers("GET", f"/api/v1/input/{cid}/status", device_id, session_id, priv),
    )
    assert st.json()["status"] == "rejected"

    # New request -> approve -> connect /ws/v1/input (first frame auth, no creds in URL)
    cid2 = client.post(
        "/api/v1/input/request",
        headers=_signed_headers("POST", "/api/v1/input/request", device_id, session_id, priv),
    ).json()["control_id"]
    runtime.input_manager.approve_control(cid2)

    ts = datetime.now(timezone.utc).isoformat()
    sig = _b64(priv.sign(f"INPUT|{cid2}|{session_id}|{ts}".encode("utf-8")))
    with client.websocket_connect("/ws/v1/input") as ws:
        ws.send_json({
            "type": "input.auth",
            "version": "1.0.0",
            "control_id": cid2,
            "device_id": device_id,
            "session_id": session_id,
            "timestamp": ts,
            "signature": sig,
        })
        ok = ws.receive_json()
        assert ok["type"] == "input.ok"

        ws.send_json({"type": "pointer_move", "version": "1.0.0", "dx": 0.1, "dy": 0.1})
        ws.send_json({"type": "button_down", "version": "1.0.0", "button": "left"})
        ws.send_json({"type": "double_click", "version": "1.0.0"})
        ws.send_json({"type": "scroll", "version": "1.0.0", "scroll_dy": -1.5})
        # Invalid keyboard event returns error without crashing
        ws.send_json({"type": "key_press", "key": "a"})
        err = ws.receive_json()
        assert err["error"]["code"] == "INVALID_INPUT"

    # On disconnect, held buttons are released automatically
    assert runtime.input_manager.controller.held_buttons == set()
    assert runtime.input_manager.get_session(cid2).status == "stopped"

    # Revocation terminates active/approved control
    cid3 = client.post(
        "/api/v1/input/request",
        headers=_signed_headers("POST", "/api/v1/input/request", device_id, session_id, priv),
    ).json()["control_id"]
    runtime.input_manager.approve_control(cid3)
    runtime.pairing_service.revoke_device(device_id)
    assert runtime.input_manager.get_session(cid3).status == "stopped"
