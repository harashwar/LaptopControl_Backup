"""Tests for Phase 3C remote keyboard controller, validation, consent, and WS protocol."""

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
from agent.input.input_models import InputEventMessage
from agent.input.keyboard_controller import SUPPORTED_KEYS, KeyboardController


class FakeKeyboardDriver:
    def __init__(self, secure: bool = False) -> None:
        self.secure = secure
        self.events: list[tuple] = []

    def is_secure_desktop(self) -> bool:
        return self.secure

    def key_down(self, vk: int) -> None:
        self.events.append(("down", vk))

    def key_up(self, vk: int) -> None:
        self.events.append(("up", vk))

    def send_unicode_char(self, code_unit: int) -> None:
        self.events.append(("unicode", code_unit))


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _make_runtime(tmp_path: Path, kb_driver: FakeKeyboardDriver) -> AgentRuntime:
    rt = AgentRuntime.create(AgentConfig(db_path=tmp_path / "phase3c_test.db"))
    rt.input_manager.keyboard_controller = KeyboardController(driver=kb_driver)
    return rt


def _seed_device(runtime: AgentRuntime) -> tuple[str, str, Ed25519PrivateKey]:
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Pixel-3C",
        device_model="Pixel 8",
        public_key=pub_b64,
        key_fingerprint="fp-3c-1",
        credential_ref="cred-3c-1",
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


def test_keyboard_controller_keys_combos_unicode_and_release() -> None:
    drv = FakeKeyboardDriver()
    ctrl = KeyboardController(driver=drv)

    # Key down/up + release_all_keys
    ctrl.key_down("ctrl")
    assert ctrl.held_keys == {"ctrl"}
    ctrl.release_all_keys()
    assert ctrl.held_keys == set()
    assert ("up", SUPPORTED_KEYS["ctrl"]) in drv.events

    # Shortcut Ctrl+C
    ctrl.send_combination(["ctrl"], "c")
    assert drv.events[-4:] == [
        ("down", SUPPORTED_KEYS["ctrl"]),
        ("down", SUPPORTED_KEYS["c"]),
        ("up", SUPPORTED_KEYS["c"]),
        ("up", SUPPORTED_KEYS["ctrl"]),
    ]

    # Unicode + Enter + Tab
    ctrl.send_text("Hi\t!\n")
    assert ("unicode", ord("H")) in drv.events
    assert ("unicode", ord("i")) in drv.events
    assert ("down", SUPPORTED_KEYS["tab"]) in drv.events
    assert ("down", SUPPORTED_KEYS["enter"]) in drv.events


def test_keyboard_controller_blocks_secure_desktop_and_invalid_keys() -> None:
    try:
        InputEventMessage.model_validate({"type": "key_down", "key": "unsupported_vk"})
        assert False, "Expected ValidationError for unsupported key"
    except ValidationError:
        pass

    drv = FakeKeyboardDriver(secure=True)
    ctrl = KeyboardController(driver=drv)
    try:
        ctrl.send_text("secret")
        assert False, "Expected PermissionError on secure desktop"
    except PermissionError:
        pass


def test_keyboard_independent_consent_ws_execution_and_revocation(tmp_path: Path) -> None:
    drv = FakeKeyboardDriver()
    runtime = _make_runtime(tmp_path, drv)
    device_id, session_id, priv = _seed_device(runtime)
    client = TestClient(create_app(runtime))

    # Unauthenticated rejected
    assert client.post("/api/v1/keyboard/request").status_code == 401

    # Request keyboard -> pending_approval
    req = client.post(
        "/api/v1/keyboard/request",
        headers=_signed_headers("POST", "/api/v1/keyboard/request", device_id, session_id, priv),
    )
    assert req.status_code == 200
    kid = req.json()["control_id"]
    assert req.json()["status"] == "pending_approval"

    # Reject flow
    runtime.input_manager.reject_keyboard(kid)
    st = client.get(
        f"/api/v1/keyboard/{kid}/status",
        headers=_signed_headers("GET", f"/api/v1/keyboard/{kid}/status", device_id, session_id, priv),
    )
    assert st.json()["status"] == "rejected"

    # New request -> approve -> connect /ws/v1/input with keyboard_id only
    kid2 = client.post(
        "/api/v1/keyboard/request",
        headers=_signed_headers("POST", "/api/v1/keyboard/request", device_id, session_id, priv),
    ).json()["control_id"]
    runtime.input_manager.approve_keyboard(kid2)

    ts = datetime.now(timezone.utc).isoformat()
    sig = _b64(priv.sign(f"INPUT||{kid2}|{session_id}|{ts}".encode("utf-8")))
    with client.websocket_connect("/ws/v1/input") as ws:
        ws.send_json({
            "type": "input.auth",
            "version": "1.0.0",
            "keyboard_id": kid2,
            "device_id": device_id,
            "session_id": session_id,
            "timestamp": ts,
            "signature": sig,
        })
        ok = ws.receive_json()
        assert ok["type"] == "input.ok"
        assert ok["keyboard_id"] == kid2

        # Mouse events must be rejected when only keyboard is approved
        ws.send_json({"type": "click", "version": "1.0.0", "button": "left"})
        err = ws.receive_json()
        assert err["error"]["code"] == "CONTROL_INACTIVE"

        # Keyboard events execute
        ws.send_json({"type": "text_input", "version": "1.0.0", "text": "ab"})
        ws.send_json({"type": "key_combination", "version": "1.0.0", "modifiers": ["ctrl"], "key": "c"})
        ws.send_json({"type": "key_down", "version": "1.0.0", "key": "shift"})

    # Disconnect releases held keys
    assert runtime.input_manager.keyboard_controller.held_keys == set()
    assert runtime.input_manager.get_keyboard_session(kid2).status == "stopped"

    # Typed text must never be stored in connection_events
    details = " ".join(e.detail or "" for e in runtime.event_repo.list_recent(limit=50))
    assert "ab" not in details

    # Revocation terminates approved keyboard session
    kid3 = client.post(
        "/api/v1/keyboard/request",
        headers=_signed_headers("POST", "/api/v1/keyboard/request", device_id, session_id, priv),
    ).json()["control_id"]
    runtime.input_manager.approve_keyboard(kid3)
    runtime.pairing_service.revoke_device(device_id)
    assert runtime.input_manager.get_keyboard_session(kid3).status == "stopped"
