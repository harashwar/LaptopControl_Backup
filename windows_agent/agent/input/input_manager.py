"""Remote control consent, session lifecycle, inactivity timeout, and input WS handler."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from agent.database.repositories import ConnectionEventRepository, DeviceRepository, SessionRepository
from agent.input.input_controller import InputController
from agent.input.input_models import InputAttachMessage, InputAuthMessage, InputEventMessage
from agent.input.keyboard_controller import KeyboardController
from agent.logging_setup import get_logger
from agent.security.crypto import verify_ed25519_signature
from agent.security.rate_limiter import SlidingWindowRateLimiter

logger = get_logger("input.manager")

MOUSE_EVENT_TYPES = frozenset(
    {"pointer_move", "button_down", "button_up", "click", "double_click", "scroll", "release_all"}
)
KEYBOARD_EVENT_TYPES = frozenset(
    {"key_down", "key_up", "text_input", "key_combination", "release_all_keys"}
)


class InputManagerError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass
class ControlSession:
    control_id: str
    device_id: str
    device_name: str
    ws_session_id: str
    status: str  # 'pending_approval', 'approved', 'rejected', 'active', 'stopped', 'expired'
    created_at: str
    expires_at: str
    last_input_at: float = field(default_factory=time.monotonic)
    stop_event: threading.Event = field(default_factory=threading.Event)
    websocket: Optional[WebSocket] = None
    loop: Optional[asyncio.AbstractEventLoop] = None


class InputControlManager:
    """Coordinates Windows approval, rate limiting, inactivity timeout, and safe cleanup."""

    def __init__(
        self,
        event_repo: ConnectionEventRepository,
        device_repo: DeviceRepository,
        session_repo: SessionRepository,
        controller: Optional[InputController] = None,
        keyboard_controller: Optional[KeyboardController] = None,
        approval_ttl_seconds: int = 45,
        inactivity_timeout_seconds: int = 300,
        rate_limit_events: int = 300,
        rate_limit_window_seconds: int = 2,
    ) -> None:
        self.event_repo = event_repo
        self.device_repo = device_repo
        self.session_repo = session_repo
        self.controller = controller or InputController()
        self.keyboard_controller = keyboard_controller or KeyboardController()
        self.approval_ttl_seconds = approval_ttl_seconds
        self.inactivity_timeout_seconds = inactivity_timeout_seconds
        self.rate_limiter = SlidingWindowRateLimiter(
            max_requests=rate_limit_events,
            window_seconds=rate_limit_window_seconds,
        )
        self._lock = threading.Lock()
        self._sessions: dict[str, ControlSession] = {}
        self._keyboard_sessions: dict[str, ControlSession] = {}

    def request_control(self, device_id: str, device_name: str, ws_session_id: str) -> ControlSession:
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=self.approval_ttl_seconds)
        with self._lock:
            for existing in self._sessions.values():
                if existing.device_id == device_id and existing.status in ("pending_approval", "approved", "active"):
                    raise InputManagerError(
                        "CONTROL_ALREADY_PENDING",
                        f"A remote-control session is already {existing.status}.",
                        409,
                    )
            control_id = str(uuid.uuid4())
            sess = ControlSession(
                control_id=control_id,
                device_id=device_id,
                device_name=device_name,
                ws_session_id=ws_session_id,
                status="pending_approval",
                created_at=now.isoformat(),
                expires_at=expires.isoformat(),
            )
            self._sessions[control_id] = sess

        self.event_repo.log(
            "input.requested",
            True,
            device_id=device_id,
            session_id=ws_session_id,
            detail=f"Remote mouse control requested by '{device_name}'",
        )
        return sess

    def list_pending_approvals(self) -> list[ControlSession]:
        now = datetime.now(timezone.utc)
        with self._lock:
            pending: list[ControlSession] = []
            for sess in self._sessions.values():
                if sess.status == "pending_approval":
                    if datetime.fromisoformat(sess.expires_at) <= now:
                        sess.status = "expired"
                    else:
                        pending.append(sess)
            return pending

    def approve_control(self, control_id: str) -> ControlSession:
        with self._lock:
            sess = self._sessions.get(control_id)
            if sess is None:
                raise InputManagerError("CONTROL_NOT_FOUND", "Control request not found", 404)
            if sess.status != "pending_approval":
                raise InputManagerError("INVALID_STATE", f"Control session is {sess.status}", 409)
            sess.status = "approved"
            sess.last_input_at = time.monotonic()
        self.event_repo.log(
            "input.approved",
            True,
            device_id=sess.device_id,
            session_id=sess.ws_session_id,
            detail=f"Remote mouse control approved for '{sess.device_name}'",
        )
        return sess

    def reject_control(self, control_id: str) -> ControlSession:
        with self._lock:
            sess = self._sessions.get(control_id)
            if sess is None:
                raise InputManagerError("CONTROL_NOT_FOUND", "Control request not found", 404)
            if sess.status in ("pending_approval", "approved"):
                sess.status = "rejected"
                sess.stop_event.set()
        self.event_repo.log(
            "input.rejected",
            True,
            device_id=sess.device_id,
            session_id=sess.ws_session_id,
            detail=f"Remote mouse control rejected for '{sess.device_name}'",
        )
        return sess

    def get_session(self, control_id: str) -> ControlSession:
        with self._lock:
            sess = self._sessions.get(control_id)
            if sess is None:
                raise InputManagerError("CONTROL_NOT_FOUND", "Control session not found", 404)
            if sess.status == "pending_approval" and datetime.fromisoformat(sess.expires_at) <= datetime.now(timezone.utc):
                sess.status = "expired"
            return sess

    def active_control(self) -> Optional[ControlSession]:
        with self._lock:
            for sess in self._sessions.values():
                if sess.status in ("approved", "active"):
                    return sess
            return None

    def stop_control(self, control_id: str, reason: str = "Stopped") -> Optional[ControlSession]:
        with self._lock:
            sess = self._sessions.get(control_id)
            if sess is None:
                return None
            if sess.status not in ("stopped", "rejected", "expired"):
                sess.status = "stopped"
            sess.stop_event.set()
            self._schedule_ws_close(sess)
        self.controller.release_all()
        self.event_repo.log(
            "input.stopped",
            True,
            device_id=sess.device_id,
            session_id=sess.ws_session_id,
            detail=reason,
        )
        return sess

    def stop_for_device(self, device_id: str, reason: str = "Device revoked or disconnected") -> None:
        with self._lock:
            targets = [
                s for s in self._sessions.values()
                if s.device_id == device_id and s.status in ("pending_approval", "approved", "active")
            ]
            kb_targets = [
                s for s in self._keyboard_sessions.values()
                if s.device_id == device_id and s.status in ("pending_approval", "approved", "active")
            ]
        for s in targets:
            self.stop_control(s.control_id, reason=reason)
        for s in kb_targets:
            self.stop_keyboard(s.control_id, reason=reason, event_type="keyboard.revoked" if "revok" in reason.lower() else "keyboard.stopped")

    def stop_for_ws_session(self, ws_session_id: str, reason: str = "Session ended") -> None:
        with self._lock:
            targets = [
                s for s in self._sessions.values()
                if s.ws_session_id == ws_session_id and s.status in ("pending_approval", "approved", "active")
            ]
            kb_targets = [
                s for s in self._keyboard_sessions.values()
                if s.ws_session_id == ws_session_id and s.status in ("pending_approval", "approved", "active")
            ]
        for s in targets:
            self.stop_control(s.control_id, reason=reason)
        for s in kb_targets:
            self.stop_keyboard(s.control_id, reason=reason, event_type="keyboard.disconnected")

    def stop_all(self, reason: str = "Agent stopped") -> None:
        with self._lock:
            targets = [
                s for s in self._sessions.values()
                if s.status in ("pending_approval", "approved", "active")
            ]
            kb_targets = [
                s for s in self._keyboard_sessions.values()
                if s.status in ("pending_approval", "approved", "active")
            ]
        for s in targets:
            self.stop_control(s.control_id, reason=reason)
        for s in kb_targets:
            self.stop_keyboard(s.control_id, reason=reason)

    # --- Independent Keyboard Control Consent & Lifecycle (Phase 3C) ---

    def request_keyboard(self, device_id: str, device_name: str, ws_session_id: str) -> ControlSession:
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=self.approval_ttl_seconds)
        with self._lock:
            for existing in self._keyboard_sessions.values():
                if existing.device_id == device_id and existing.status in ("pending_approval", "approved", "active"):
                    raise InputManagerError(
                        "KEYBOARD_ALREADY_PENDING",
                        f"A keyboard-control session is already {existing.status}.",
                        409,
                    )
            kb_id = str(uuid.uuid4())
            sess = ControlSession(
                control_id=kb_id,
                device_id=device_id,
                device_name=device_name,
                ws_session_id=ws_session_id,
                status="pending_approval",
                created_at=now.isoformat(),
                expires_at=expires.isoformat(),
            )
            self._keyboard_sessions[kb_id] = sess

        self.event_repo.log(
            "keyboard.requested",
            True,
            device_id=device_id,
            session_id=ws_session_id,
            detail=f"Remote keyboard control requested by '{device_name}'",
        )
        return sess

    def list_pending_keyboard_approvals(self) -> list[ControlSession]:
        now = datetime.now(timezone.utc)
        with self._lock:
            pending: list[ControlSession] = []
            for sess in self._keyboard_sessions.values():
                if sess.status == "pending_approval":
                    if datetime.fromisoformat(sess.expires_at) <= now:
                        sess.status = "expired"
                    else:
                        pending.append(sess)
            return pending

    def approve_keyboard(self, keyboard_id: str) -> ControlSession:
        with self._lock:
            sess = self._keyboard_sessions.get(keyboard_id)
            if sess is None:
                raise InputManagerError("KEYBOARD_NOT_FOUND", "Keyboard request not found", 404)
            if sess.status != "pending_approval":
                raise InputManagerError("INVALID_STATE", f"Keyboard session is {sess.status}", 409)
            sess.status = "approved"
            sess.last_input_at = time.monotonic()
        self.event_repo.log(
            "keyboard.approved",
            True,
            device_id=sess.device_id,
            session_id=sess.ws_session_id,
            detail=f"Remote keyboard control approved for '{sess.device_name}'",
        )
        return sess

    def reject_keyboard(self, keyboard_id: str) -> ControlSession:
        with self._lock:
            sess = self._keyboard_sessions.get(keyboard_id)
            if sess is None:
                raise InputManagerError("KEYBOARD_NOT_FOUND", "Keyboard request not found", 404)
            if sess.status in ("pending_approval", "approved"):
                sess.status = "rejected"
                sess.stop_event.set()
        self.event_repo.log(
            "keyboard.rejected",
            True,
            device_id=sess.device_id,
            session_id=sess.ws_session_id,
            detail=f"Remote keyboard control rejected for '{sess.device_name}'",
        )
        return sess

    def get_keyboard_session(self, keyboard_id: str) -> ControlSession:
        with self._lock:
            sess = self._keyboard_sessions.get(keyboard_id)
            if sess is None:
                raise InputManagerError("KEYBOARD_NOT_FOUND", "Keyboard session not found", 404)
            if sess.status == "pending_approval" and datetime.fromisoformat(sess.expires_at) <= datetime.now(timezone.utc):
                sess.status = "expired"
            return sess

    def active_keyboard(self) -> Optional[ControlSession]:
        with self._lock:
            for sess in self._keyboard_sessions.values():
                if sess.status in ("approved", "active"):
                    return sess
            return None

    def stop_keyboard(
        self,
        keyboard_id: str,
        reason: str = "Stopped",
        event_type: str = "keyboard.stopped",
    ) -> Optional[ControlSession]:
        with self._lock:
            sess = self._keyboard_sessions.get(keyboard_id)
            if sess is None:
                return None
            if sess.status not in ("stopped", "rejected", "expired"):
                sess.status = "stopped"
            sess.stop_event.set()
        self.keyboard_controller.release_all_keys()
        self.event_repo.log(
            event_type,
            True,
            device_id=sess.device_id,
            session_id=sess.ws_session_id,
            detail=reason,
        )
        return sess

    @staticmethod
    def _schedule_ws_close(sess: ControlSession) -> None:
        ws, loop = sess.websocket, sess.loop
        if ws is not None and loop is not None:
            try:
                asyncio.run_coroutine_threadsafe(ws.close(code=1000, reason="Control stopped"), loop)
            except Exception:
                pass

    def execute_event(self, sess: ControlSession, event: InputEventMessage) -> None:
        """Execute a validated mouse event for an active, approved session."""
        if sess.status != "active" or sess.stop_event.is_set():
            raise InputManagerError("CONTROL_INACTIVE", "Remote control is not active", 403)
        if not self.rate_limiter.allow(sess.control_id):
            raise InputManagerError("RATE_LIMITED", "Input rate limit exceeded", 429)

        if event.type == "pointer_move":
            if event.x is not None and event.y is not None:
                self.controller.move_normalized(event.x, event.y)
            elif event.dx is not None and event.dy is not None:
                self.controller.move_relative(event.dx, event.dy)
        elif event.type == "button_down" and event.button is not None:
            self.controller.button_down(event.button)
        elif event.type == "button_up" and event.button is not None:
            self.controller.button_up(event.button)
        elif event.type == "click" and event.button is not None:
            self.controller.click(event.button)
        elif event.type == "double_click":
            self.controller.double_click()
        elif event.type == "scroll" and (event.scroll_dy is not None or event.scroll_dx is not None):
            self.controller.scroll(
                scroll_dy=event.scroll_dy or 0.0,
                scroll_dx=event.scroll_dx or 0.0,
            )
        elif event.type == "release_all":
            self.controller.release_all()

        sess.last_input_at = time.monotonic()

    def execute_keyboard_event(self, kb_sess: ControlSession, event: InputEventMessage) -> None:
        """Execute a validated keyboard event for an active, approved keyboard session."""
        if kb_sess.status != "active" or kb_sess.stop_event.is_set():
            raise InputManagerError("KEYBOARD_INACTIVE", "Remote keyboard control is not active", 403)
        if not self.rate_limiter.allow(kb_sess.control_id):
            raise InputManagerError("RATE_LIMITED", "Input rate limit exceeded", 429)

        if event.type == "key_down" and event.key is not None:
            self.keyboard_controller.key_down(event.key)
        elif event.type == "key_up" and event.key is not None:
            self.keyboard_controller.key_up(event.key)
        elif event.type == "text_input" and event.text is not None:
            self.keyboard_controller.send_text(event.text)
        elif event.type == "key_combination" and event.key is not None:
            self.keyboard_controller.send_combination(event.modifiers, event.key)
        elif event.type == "release_all_keys":
            self.keyboard_controller.release_all_keys()

        kb_sess.last_input_at = time.monotonic()

    @staticmethod
    def _verify_ts(ts_str: str) -> bool:
        try:
            req_ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            if req_ts.tzinfo is None:
                req_ts = req_ts.replace(tzinfo=timezone.utc)
            return abs((datetime.now(timezone.utc) - req_ts).total_seconds()) <= 120
        except ValueError:
            return False

    async def handle_input_websocket(self, websocket: WebSocket) -> None:
        """Authenticate via first JSON frame (no secrets in URL) and process mouse & keyboard events."""
        await websocket.accept()
        try:
            raw_auth = await asyncio.wait_for(websocket.receive_text(), timeout=10.0)
            auth = InputAuthMessage.model_validate_json(raw_auth)
        except Exception:
            await websocket.close(code=4001, reason="Invalid or timed-out input auth")
            return

        device = self.device_repo.get_by_id(auth.device_id)
        if device is None or device.status != "active":
            await websocket.close(code=4003, reason="Unauthorized or revoked device")
            return

        ws_sess = self.session_repo.get_by_id(auth.session_id)
        if ws_sess is None or ws_sess.device_id != device.id or ws_sess.status != "active":
            await websocket.close(code=4001, reason="Active authenticated session required")
            return

        if not self._verify_ts(auth.timestamp):
            await websocket.close(code=4001, reason="Auth timestamp expired or invalid")
            return

        if auth.keyboard_id is None:
            signed_str = f"INPUT|{auth.control_id}|{auth.session_id}|{auth.timestamp}"
        else:
            signed_str = f"INPUT|{auth.control_id or ''}|{auth.keyboard_id}|{auth.session_id}|{auth.timestamp}"

        if not verify_ed25519_signature(device.public_key, signed_str.encode("utf-8"), auth.signature):
            await websocket.close(code=4001, reason="Invalid input signature")
            return

        loop = asyncio.get_running_loop()
        mouse_sess: Optional[ControlSession] = None
        kb_sess: Optional[ControlSession] = None

        if auth.control_id:
            try:
                mouse_sess = self.get_session(auth.control_id)
            except InputManagerError:
                await websocket.close(code=4004, reason="Control session not found")
                return
            if mouse_sess.device_id != device.id or mouse_sess.ws_session_id != auth.session_id or mouse_sess.status != "approved":
                await websocket.close(code=4003, reason=f"Control status is {mouse_sess.status}")
                return
            with self._lock:
                mouse_sess.status = "active"
                mouse_sess.websocket = websocket
                mouse_sess.loop = loop
                mouse_sess.last_input_at = time.monotonic()
                mouse_sess.stop_event.clear()
            self.event_repo.log(
                "input.started",
                True,
                device_id=device.id,
                session_id=auth.session_id,
                detail=f"Remote mouse control started for '{device.device_name}'",
            )

        if auth.keyboard_id:
            try:
                kb_sess = self.get_keyboard_session(auth.keyboard_id)
            except InputManagerError:
                await websocket.close(code=4004, reason="Keyboard session not found")
                return
            if kb_sess.device_id != device.id or kb_sess.ws_session_id != auth.session_id or kb_sess.status != "approved":
                await websocket.close(code=4003, reason=f"Keyboard status is {kb_sess.status}")
                return
            with self._lock:
                kb_sess.status = "active"
                kb_sess.last_input_at = time.monotonic()
                kb_sess.stop_event.clear()
            self.event_repo.log(
                "keyboard.started",
                True,
                device_id=device.id,
                session_id=auth.session_id,
                detail=f"Remote keyboard control started for '{device.device_name}'",
            )

        await websocket.send_json({
            "type": "input.ok",
            "control_id": mouse_sess.control_id if mouse_sess else None,
            "keyboard_id": kb_sess.control_id if kb_sess else None,
        })

        try:
            while True:
                mouse_active = mouse_sess is not None and not mouse_sess.stop_event.is_set() and mouse_sess.status == "active"
                kb_active = kb_sess is not None and not kb_sess.stop_event.is_set() and kb_sess.status == "active"
                if not mouse_active and not kb_active:
                    break

                try:
                    raw_evt = await asyncio.wait_for(websocket.receive_text(), timeout=2.0)
                except asyncio.TimeoutError:
                    now_m = time.monotonic()
                    if mouse_active and mouse_sess is not None and (now_m - mouse_sess.last_input_at) >= self.inactivity_timeout_seconds:
                        self.event_repo.log(
                            "input.timeout",
                            True,
                            device_id=device.id,
                            session_id=auth.session_id,
                            detail="Remote mouse control stopped due to inactivity timeout",
                        )
                        self.stop_control(mouse_sess.control_id, reason="Inactivity timeout")
                        await websocket.send_json({"error": {"code": "INACTIVITY_TIMEOUT", "message": "Remote control timed out due to inactivity"}})
                    if kb_active and kb_sess is not None and (now_m - kb_sess.last_input_at) >= self.inactivity_timeout_seconds:
                        self.stop_keyboard(kb_sess.control_id, reason="Inactivity timeout", event_type="keyboard.timeout")
                        await websocket.send_json({"error": {"code": "KEYBOARD_TIMEOUT", "message": "Remote keyboard timed out due to inactivity"}})
                    continue

                fresh_dev = self.device_repo.get_by_id(device.id)
                fresh_ws = self.session_repo.get_by_id(auth.session_id)
                if fresh_dev is None or fresh_dev.status != "active" or fresh_ws is None or fresh_ws.status != "active":
                    await websocket.close(code=4003, reason="Session or device no longer active")
                    break

                # Check for attach frame (keyboard.attach / mouse.attach)
                try:
                    raw_dict = json.loads(raw_evt)
                except json.JSONDecodeError:
                    await websocket.send_json({"error": {"code": "INVALID_INPUT", "message": "Malformed JSON"}})
                    continue

                msg_type = raw_dict.get("type") if isinstance(raw_dict, dict) else None
                if msg_type in ("keyboard.attach", "mouse.attach"):
                    try:
                        att = InputAttachMessage.model_validate(raw_dict)
                    except ValidationError:
                        await websocket.send_json({"error": {"code": "INVALID_INPUT", "message": "Malformed attach message"}})
                        continue
                    if not self._verify_ts(att.timestamp):
                        await websocket.send_json({"error": {"code": "INVALID_TIMESTAMP", "message": "Expired attach timestamp"}})
                        continue
                    prefix = "KEYBOARD" if att.type == "keyboard.attach" else "MOUSE"
                    sig_msg = f"{prefix}|{att.target_id}|{auth.session_id}|{att.timestamp}".encode("utf-8")
                    if not verify_ed25519_signature(device.public_key, sig_msg, att.signature):
                        await websocket.send_json({"error": {"code": "INVALID_SIGNATURE", "message": "Invalid attach signature"}})
                        continue
                    try:
                        if att.type == "keyboard.attach":
                            cand = self.get_keyboard_session(att.target_id)
                            if cand.device_id != device.id or cand.ws_session_id != auth.session_id or cand.status != "approved":
                                await websocket.send_json({"error": {"code": "KEYBOARD_INACTIVE", "message": "Keyboard not approved"}})
                                continue
                            with self._lock:
                                cand.status = "active"
                                cand.last_input_at = time.monotonic()
                                cand.stop_event.clear()
                            kb_sess = cand
                            self.event_repo.log("keyboard.started", True, device_id=device.id, session_id=auth.session_id, detail=f"Remote keyboard control started for '{device.device_name}'")
                            await websocket.send_json({"type": "keyboard.ok", "keyboard_id": kb_sess.control_id})
                        else:
                            cand = self.get_session(att.target_id)
                            if cand.device_id != device.id or cand.ws_session_id != auth.session_id or cand.status != "approved":
                                await websocket.send_json({"error": {"code": "CONTROL_INACTIVE", "message": "Mouse control not approved"}})
                                continue
                            with self._lock:
                                cand.status = "active"
                                cand.websocket = websocket
                                cand.loop = loop
                                cand.last_input_at = time.monotonic()
                                cand.stop_event.clear()
                            mouse_sess = cand
                            self.event_repo.log("input.started", True, device_id=device.id, session_id=auth.session_id, detail=f"Remote mouse control started for '{device.device_name}'")
                            await websocket.send_json({"type": "mouse.ok", "control_id": mouse_sess.control_id})
                    except InputManagerError as exc:
                        await websocket.send_json({"error": {"code": exc.code, "message": exc.message}})
                    continue

                try:
                    evt = InputEventMessage.model_validate(raw_dict)
                except (ValidationError, ValueError):
                    await websocket.send_json({"error": {"code": "INVALID_INPUT", "message": "Malformed or unsupported input event"}})
                    continue

                try:
                    if evt.type in MOUSE_EVENT_TYPES:
                        if mouse_sess is None:
                            raise InputManagerError("CONTROL_INACTIVE", "Remote mouse control is not active", 403)
                        self.execute_event(mouse_sess, evt)
                    elif evt.type in KEYBOARD_EVENT_TYPES:
                        if kb_sess is None:
                            raise InputManagerError("KEYBOARD_INACTIVE", "Remote keyboard control is not active", 403)
                        self.execute_keyboard_event(kb_sess, evt)
                except InputManagerError as exc:
                    await websocket.send_json({"error": {"code": exc.code, "message": exc.message}})
                except PermissionError as exc:
                    await websocket.send_json({"error": {"code": "SECURE_DESKTOP", "message": str(exc)}})
                    break
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.warning("Input WebSocket ended with error: %s", exc)
        finally:
            self.controller.release_all()
            self.keyboard_controller.release_all_keys()
            if mouse_sess is not None:
                mouse_sess.stop_event.set()
                with self._lock:
                    mouse_sess.websocket = None
                    mouse_sess.loop = None
                    if mouse_sess.status == "active":
                        mouse_sess.status = "stopped"
                self.event_repo.log(
                    "input.stopped",
                    True,
                    device_id=device.id,
                    session_id=auth.session_id,
                    detail="Remote mouse control ended",
                )
            if kb_sess is not None:
                kb_sess.stop_event.set()
                with self._lock:
                    if kb_sess.status == "active":
                        kb_sess.status = "stopped"
                self.event_repo.log(
                    "keyboard.stopped",
                    True,
                    device_id=device.id,
                    session_id=auth.session_id,
                    detail="Remote keyboard control ended",
                )
            try:
                await websocket.close(code=1000, reason="Control ended")
            except Exception:
                pass
