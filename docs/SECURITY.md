# Security Architecture (Phase 1)

## Threat Model & Controls

| Threat | Mitigation in Phase 1 |
| --- | --- |
| Unauthorized LAN device connects | Ed25519 asymmetric device authentication; only paired & active devices can open `/ws/v1` sessions. |
| Silent pairing / drive-by pairing | One-time high-entropy pairing challenge (`secrets.token_urlsafe(32)`), short TTL (default 120s), and mandatory interactive confirmation on Windows UI. |
| Replay of pairing QR code | Pairing requests are single-use (`pending` -> `awaiting_confirmation` -> `approved`/`rejected`/`expired`) and invalidated immediately upon use or expiry. |
| Replay of WebSocket auth | Server generates a fresh 32-byte random `nonce` per WebSocket connection and binds it to that connection's handshake. |
| Plaintext private key exposure | Windows agent stores **only** device Ed25519 public keys (`public_key`) and `credential_ref` in SQLite. Android stores its Ed25519 private key in Android Keystore-backed `flutter_secure_storage`. |
| Lost or stolen phone | Instant device revocation from Windows UI (`status = 'revoked'`), immediately rejecting future auth and terminating active WebSocket sessions. |
| Brute-force / DoS on pairing or WS | Token-bucket / sliding-window rate limiter on `/api/v1/pair/*` and per-connection WebSocket message rate limiting. |
| Information leakage in errors | Safe error responses (`code`, generic `message`, `retryable`) without stack traces, SQL errors, or internal paths. |
| Public internet exposure | Phase 1 binds to local network only; no UPnP, port forwarding, or public relay is enabled. |
| Arbitrary command execution | Explicitly excluded from Phase 1; no shell/terminal/input endpoints exist. |
