"""Authenticated WebSocket session manager and message router."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
from typing import Optional

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from agent import __version__
from agent.connection.protocol import ProtocolEnvelope, make_error_message, make_message
from agent.database.repositories import (
    ConnectionEventRepository,
    DeviceRepository,
    SessionRepository,
)
from agent.logging_setup import get_logger
from agent.security.crypto import generate_nonce, verify_ed25519_signature
from agent.security.rate_limiter import SlidingWindowRateLimiter
from agent.system.telemetry import collect_system_status

logger = get_logger("connection.ws")


class WebSocketSessionManager:
    """Manages active authenticated WebSocket connections and revocation kickouts."""

    def __init__(
        self,
        agent_id: str,
        device_repo: DeviceRepository,
        session_repo: SessionRepository,
        event_repo: ConnectionEventRepository,
        ws_rate_limiter: SlidingWindowRateLimiter,
        on_session_ended=None,
        on_device_revoked=None,
    ) -> None:
        self.agent_id = agent_id
        self.device_repo = device_repo
        self.session_repo = session_repo
        self.event_repo = event_repo
        self.ws_rate_limiter = ws_rate_limiter
        self._on_session_ended = on_session_ended
        self._on_device_revoked = on_device_revoked
        self._lock = threading.Lock()
        self._active: dict[str, dict[str, tuple[WebSocket, asyncio.AbstractEventLoop]]] = {}

    def register_connection(
        self,
        device_id: str,
        session_id: str,
        websocket: WebSocket,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        with self._lock:
            self._active.setdefault(device_id, {})[session_id] = (websocket, loop)

    def unregister_connection(self, device_id: str, session_id: str) -> None:
        with self._lock:
            sessions = self._active.get(device_id)
            if sessions is not None:
                sessions.pop(session_id, None)
                if not sessions:
                    self._active.pop(device_id, None)

    def active_session_count(self) -> int:
        with self._lock:
            return sum(len(s) for s in self._active.values())

    def disconnect_device(self, device_id: str) -> None:
        """Force-close all active WebSocket connections for a revoked device."""
        with self._lock:
            targets = list(self._active.pop(device_id, {}).items())

        for session_id, (ws, loop) in targets:
            try:
                asyncio.run_coroutine_threadsafe(
                    self._close_revoked(ws, session_id), loop
                )
            except Exception as exc:
                logger.warning("Failed to schedule revoked close: %s", exc)

    @staticmethod
    async def _close_revoked(ws: WebSocket, session_id: str) -> None:
        try:
            await ws.send_json(
                make_error_message(
                    code="DEVICE_REVOKED",
                    message="Device access has been revoked",
                    retryable=False,
                    msg_type="session.closed",
                    session_id=session_id,
                )
            )
            await ws.close(code=4003, reason="Device revoked")
        except Exception:
            pass

    async def handle_connection(self, websocket: WebSocket) -> None:
        """Run the full authenticated WebSocket lifecycle for one client."""
        await websocket.accept()
        remote_ip = websocket.client.host if websocket.client else None
        nonce = generate_nonce(32)
        agent_name = socket.gethostname() or "Windows-PC"

        # Step 1: Send auth.challenge
        await websocket.send_json(
            make_message(
                "auth.challenge",
                payload={
                    "nonce": nonce,
                    "agent_id": self.agent_id,
                    "agent_name": agent_name,
                },
            )
        )

        # Step 2: Receive and validate auth.response
        try:
            raw_auth = await asyncio.wait_for(websocket.receive_text(), timeout=15.0)
            envelope = ProtocolEnvelope.model_validate_json(raw_auth)
        except asyncio.TimeoutError:
            await websocket.send_json(
                make_error_message("AUTH_TIMEOUT", "Authentication timed out", msg_type="auth.error")
            )
            await websocket.close(code=4001, reason="Authentication timeout")
            return
        except (ValidationError, json.JSONDecodeError, ValueError):
            await websocket.send_json(
                make_error_message("INVALID_MESSAGE", "Invalid authentication message", msg_type="auth.error")
            )
            await websocket.close(code=4001, reason="Invalid message")
            return
        except WebSocketDisconnect:
            return

        if envelope.type != "auth.response":
            await websocket.send_json(
                make_error_message("AUTH_REQUIRED", "Expected auth.response", msg_type="auth.error")
            )
            await websocket.close(code=4001, reason="Auth required")
            return

        device_id = str(envelope.payload.get("device_id", ""))
        client_nonce = str(envelope.payload.get("nonce", ""))
        signature = str(envelope.payload.get("signature", ""))

        device = self.device_repo.get_by_id(device_id) if device_id else None
        if device is None or device.status != "active":
            self.event_repo.log(
                "ws.auth",
                False,
                device_id=device.id if device else None,
                remote_ip=remote_ip,
                detail="Unknown or revoked device",
            )
            await websocket.send_json(
                make_error_message("AUTH_FAILED", "Device is not authorized", msg_type="auth.error")
            )
            await websocket.close(code=4003, reason="Unauthorized")
            return

        if client_nonce != nonce:
            self.event_repo.log(
                "ws.auth",
                False,
                device_id=device.id,
                remote_ip=remote_ip,
                detail="Nonce mismatch",
            )
            await websocket.send_json(
                make_error_message("AUTH_FAILED", "Authentication failed", msg_type="auth.error")
            )
            await websocket.close(code=4001, reason="Nonce mismatch")
            return

        signed_message = f"{nonce}|{device.id}".encode("utf-8")
        if not verify_ed25519_signature(device.public_key, signed_message, signature):
            self.event_repo.log(
                "ws.auth",
                False,
                device_id=device.id,
                remote_ip=remote_ip,
                detail="Invalid Ed25519 signature",
            )
            await websocket.send_json(
                make_error_message("AUTH_FAILED", "Authentication failed", msg_type="auth.error")
            )
            await websocket.close(code=4001, reason="Invalid signature")
            return

        # Step 3: Create session & confirm auth.ok
        session = self.session_repo.create(device_id=device.id, remote_ip=remote_ip)
        self.device_repo.touch_last_seen(device.id)
        self.event_repo.log(
            "ws.connected",
            True,
            device_id=device.id,
            session_id=session.id,
            remote_ip=remote_ip,
            detail=f"Authenticated '{device.device_name}'",
        )
        loop = asyncio.get_running_loop()
        self.register_connection(device.id, session.id, websocket, loop)

        await websocket.send_json(
            make_message(
                "auth.ok",
                session_id=session.id,
                payload={
                    "session_id": session.id,
                    "device_id": device.id,
                    "agent_version": __version__,
                },
            )
        )

        # Step 4: Operational message loop
        close_status = "disconnected"
        try:
            while True:
                raw_msg = await websocket.receive_text()

                # Check device is still active (not revoked mid-session)
                fresh_device = self.device_repo.get_by_id(device.id)
                if fresh_device is None or fresh_device.status != "active":
                    close_status = "revoked"
                    await websocket.send_json(
                        make_error_message(
                            "DEVICE_REVOKED",
                            "Device access has been revoked",
                            msg_type="session.closed",
                            session_id=session.id,
                        )
                    )
                    await websocket.close(code=4003, reason="Device revoked")
                    break

                if not self.ws_rate_limiter.allow(session.id):
                    await websocket.send_json(
                        make_error_message(
                            "RATE_LIMITED",
                            "Too many messages; slow down",
                            retryable=True,
                            session_id=session.id,
                        )
                    )
                    continue

                try:
                    msg = ProtocolEnvelope.model_validate_json(raw_msg)
                except (ValidationError, json.JSONDecodeError, ValueError):
                    await websocket.send_json(
                        make_error_message(
                            "INVALID_MESSAGE",
                            "Malformed protocol message",
                            retryable=False,
                            session_id=session.id,
                        )
                    )
                    continue

                self.session_repo.touch(session.id)
                self.device_repo.touch_last_seen(device.id)

                if msg.type == "ping":
                    await websocket.send_json(
                        make_message("pong", payload={}, session_id=session.id)
                    )
                elif msg.type == "system.status.get":
                    status_model = collect_system_status(connection_status="connected")
                    await websocket.send_json(
                        make_message(
                            "system.status",
                            payload=status_model.model_dump(),
                            session_id=session.id,
                        )
                    )
                elif msg.type == "session.close":
                    close_status = "closed"
                    await websocket.send_json(
                        make_message("session.closed", payload={}, session_id=session.id)
                    )
                    await websocket.close(code=1000, reason="Client closed session")
                    break
                else:
                    await websocket.send_json(
                        make_error_message(
                            "UNSUPPORTED_MESSAGE_TYPE",
                            f"Message type '{msg.type}' is not supported in Phase 1",
                            retryable=False,
                            session_id=session.id,
                        )
                    )
        except WebSocketDisconnect:
            pass
        finally:
            self.unregister_connection(device.id, session.id)
            self.session_repo.close(session.id, status=close_status)
            if self._on_session_ended is not None:
                try:
                    self._on_session_ended(session.id, f"WebSocket ended ({close_status})")
                except Exception:
                    pass
            if close_status == "revoked" and self._on_device_revoked is not None:
                try:
                    self._on_device_revoked(device.id, "Device revoked")
                except Exception:
                    pass
            self.event_repo.log(
                "ws.disconnected",
                True,
                device_id=device.id,
                session_id=session.id,
                remote_ip=remote_ip,
                detail=f"Session ended ({close_status})",
            )
