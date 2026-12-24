"""Cryptographic utilities for Ed25519 authentication and DPAPI protection."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from typing import Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def generate_challenge(num_bytes: int = 32) -> str:
    """Generate a URL-safe high-entropy one-time pairing challenge."""
    return secrets.token_urlsafe(num_bytes)


def generate_nonce(num_bytes: int = 32) -> str:
    """Generate a standard base64-encoded 32-byte WebSocket auth nonce."""
    return base64.b64encode(secrets.token_bytes(num_bytes)).decode("ascii")


def hash_challenge(challenge: str) -> str:
    """Return SHA-256 hex digest of a pairing challenge for storage."""
    return hashlib.sha256(challenge.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    """Compare two strings in constant time."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def compute_key_fingerprint(public_key_b64: str) -> str:
    """Validate a base64-encoded 32-byte Ed25519 public key and return its SHA-256 hex fingerprint."""
    raw = base64.b64decode(public_key_b64, validate=True)
    if len(raw) != 32:
        raise ValueError("Ed25519 public key must be exactly 32 bytes")
    # Validate that the bytes represent a valid Ed25519 public key
    Ed25519PublicKey.from_public_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def verify_ed25519_signature(
    public_key_b64: str,
    message: bytes,
    signature_b64: str,
) -> bool:
    """Verify a base64-encoded Ed25519 signature over message bytes."""
    try:
        pub_raw = base64.b64decode(public_key_b64, validate=True)
        sig_raw = base64.b64decode(signature_b64, validate=True)
        if len(pub_raw) != 32 or len(sig_raw) != 64:
            return False
        pub_key = Ed25519PublicKey.from_public_bytes(pub_raw)
        pub_key.verify(sig_raw, message)
        return True
    except (ValueError, InvalidSignature):
        return False


def make_credential_ref(fingerprint: str) -> str:
    """Create a non-secret credential reference string for SQLite storage."""
    return f"ed25519_pub:{fingerprint}"


def dpapi_protect(data: bytes) -> Optional[bytes]:
    """Protect sensitive local bytes with Windows DPAPI when available."""
    try:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char)),
            ]

        crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        in_blob = DATA_BLOB(len(data), ctypes.create_string_buffer(data, len(data)))
        out_blob = DATA_BLOB()
        if not crypt32.CryptProtectData(
            ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)
        ):
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None
