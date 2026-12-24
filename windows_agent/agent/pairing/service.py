"""Pairing workflow service: one-time QR challenges, verification, and Windows approval."""

from __future__ import annotations

import socket
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from agent.database.repositories import (
    ConnectionEventRepository,
    DeviceRecord,
    DeviceRepository,
    PairingRepository,
    PairingRequestRecord,
)
from agent.discovery.mdns import get_local_lan_ip
from agent.logging_setup import get_logger
from agent.security.crypto import (
    compute_key_fingerprint,
    constant_time_equals,
    generate_challenge,
    hash_challenge,
    make_credential_ref,
    verify_ed25519_signature,
)

logger = get_logger("pairing.service")


class PairingError(Exception):
    """Domain error with safe HTTP status code and public error code."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True)
class PairingChallengeBundle:
    pairing_id: str
    challenge: str
    expires_at: str
    qr_payload: dict[str, object]


class PairingService:
    """Coordinates one-time QR pairing and device revocation."""

    def __init__(
        self,
        agent_id: str,
        port: int,
        protocol_version: str,
        pairing_ttl_seconds: int,
        pairing_repo: PairingRepository,
        device_repo: DeviceRepository,
        event_repo: ConnectionEventRepository,
        on_device_revoked: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.agent_id = agent_id
        self.port = port
        self.protocol_version = protocol_version
        self.pairing_ttl_seconds = pairing_ttl_seconds
        self.pairing_repo = pairing_repo
        self.device_repo = device_repo
        self.event_repo = event_repo
        self.on_device_revoked = on_device_revoked

    @staticmethod
    def _is_expired(record: PairingRequestRecord) -> bool:
        expires = datetime.fromisoformat(record.expires_at)
        return datetime.now(timezone.utc) >= expires

    def create_pairing_challenge(self, host_override: Optional[str] = None) -> PairingChallengeBundle:
        """Create a new one-time pairing challenge and QR payload."""
        pairing_id = str(uuid.uuid4())
        challenge = generate_challenge(32)
        challenge_digest = hash_challenge(challenge)
        expires_at = (
            datetime.now(timezone.utc) + timedelta(seconds=self.pairing_ttl_seconds)
        ).isoformat()

        self.pairing_repo.create(
            pairing_id=pairing_id,
            challenge_hash=challenge_digest,
            expires_at=expires_at,
        )
        host = host_override or get_local_lan_ip()
        agent_name = socket.gethostname() or "Windows-PC"
        qr_payload: dict[str, object] = {
            "v": self.protocol_version,
            "host": host,
            "port": self.port,
            "agent_id": self.agent_id,
            "agent_name": agent_name,
            "pairing_id": pairing_id,
            "challenge": challenge,
            "expires_at": expires_at,
        }
        logger.info("Created pairing challenge", extra={"extra_data": {"pairing_id": pairing_id}})
        return PairingChallengeBundle(
            pairing_id=pairing_id,
            challenge=challenge,
            expires_at=expires_at,
            qr_payload=qr_payload,
        )

    def submit_pairing_request(
        self,
        pairing_id: str,
        challenge: str,
        device_name: str,
        device_model: Optional[str],
        public_key: str,
        proof: str,
        remote_ip: Optional[str] = None,
    ) -> PairingRequestRecord:
        """Validate a pairing request from an Android device and queue it for Windows confirmation."""
        record = self.pairing_repo.get_by_id(pairing_id)
        if record is None:
            self.event_repo.log(
                "pairing.submit", False, remote_ip=remote_ip, detail="Unknown pairing_id"
            )
            raise PairingError(404, "PAIRING_NOT_FOUND", "Pairing request not found")

        if self._is_expired(record):
            self.pairing_repo.mark_expired(pairing_id)
            self.event_repo.log(
                "pairing.submit", False, remote_ip=remote_ip, detail="Pairing expired"
            )
            raise PairingError(410, "PAIRING_EXPIRED", "Pairing challenge has expired")

        if record.status != "pending":
            self.event_repo.log(
                "pairing.submit",
                False,
                remote_ip=remote_ip,
                detail=f"Invalid state: {record.status}",
            )
            raise PairingError(409, "PAIRING_ALREADY_USED", "Pairing challenge is no longer available")

        if not constant_time_equals(hash_challenge(challenge), record.challenge_hash):
            self.event_repo.log(
                "pairing.submit", False, remote_ip=remote_ip, detail="Invalid challenge"
            )
            raise PairingError(400, "INVALID_CHALLENGE", "Invalid pairing challenge")

        try:
            compute_key_fingerprint(public_key)
        except ValueError as exc:
            self.event_repo.log(
                "pairing.submit", False, remote_ip=remote_ip, detail="Malformed public key"
            )
            raise PairingError(400, "INVALID_PUBLIC_KEY", "Invalid device public key") from exc

        if not verify_ed25519_signature(public_key, challenge.encode("utf-8"), proof):
            self.event_repo.log(
                "pairing.submit", False, remote_ip=remote_ip, detail="Invalid proof signature"
            )
            raise PairingError(400, "INVALID_PROOF", "Cryptographic proof verification failed")

        self.pairing_repo.mark_awaiting_confirmation(
            pairing_id=pairing_id,
            device_name=device_name.strip()[:80],
            device_model=device_model.strip()[:80] if device_model else None,
            public_key=public_key,
        )
        self.event_repo.log(
            "pairing.awaiting_confirmation",
            True,
            remote_ip=remote_ip,
            detail=f"Device '{device_name}' awaiting Windows confirmation",
        )
        updated = self.pairing_repo.get_by_id(pairing_id)
        assert updated is not None
        return updated

    def get_pairing_status(self, pairing_id: str) -> PairingRequestRecord:
        """Return current pairing status, automatically marking expired requests."""
        record = self.pairing_repo.get_by_id(pairing_id)
        if record is None:
            raise PairingError(404, "PAIRING_NOT_FOUND", "Pairing request not found")
        if record.status in ("pending", "awaiting_confirmation") and self._is_expired(record):
            self.pairing_repo.mark_expired(pairing_id)
            record = self.pairing_repo.get_by_id(pairing_id)
            assert record is not None
        return record

    def approve_pairing(self, pairing_id: str) -> DeviceRecord:
        """Approve an awaiting pairing request on Windows and register the device."""
        record = self.get_pairing_status(pairing_id)
        if record.status == "expired":
            raise PairingError(410, "PAIRING_EXPIRED", "Pairing request has expired")
        if record.status != "awaiting_confirmation" or not record.pending_public_key:
            raise PairingError(409, "PAIRING_INVALID_STATE", "Pairing is not awaiting confirmation")

        fingerprint = compute_key_fingerprint(record.pending_public_key)
        cred_ref = make_credential_ref(fingerprint)
        device = self.device_repo.create_or_reactivate(
            device_name=record.device_name or "Android Device",
            device_model=record.device_model,
            public_key=record.pending_public_key,
            key_fingerprint=fingerprint,
            credential_ref=cred_ref,
        )
        self.pairing_repo.mark_approved(pairing_id, device.id)
        self.event_repo.log(
            "pairing.approved",
            True,
            device_id=device.id,
            detail=f"Paired device '{device.device_name}'",
        )
        return device

    def reject_pairing(self, pairing_id: str) -> None:
        """Reject an awaiting or pending pairing request on Windows."""
        record = self.get_pairing_status(pairing_id)
        if record.status in ("approved", "rejected", "expired"):
            return
        self.pairing_repo.mark_rejected(pairing_id)
        self.event_repo.log(
            "pairing.rejected",
            False,
            detail=f"Pairing rejected on Windows for '{record.device_name or pairing_id}'",
        )

    def revoke_device(self, device_id: str) -> bool:
        """Revoke a paired device and notify active WebSocket connections."""
        revoked = self.device_repo.revoke(device_id)
        if revoked:
            self.event_repo.log(
                "device.revoked",
                True,
                device_id=device_id,
                detail="Device access revoked from Windows",
            )
            if self.on_device_revoked is not None:
                self.on_device_revoked(device_id)
        return revoked
