# API & Protocol Specification (v1.0.0)

## 1. Discovery (mDNS / DNS-SD)

- **Service Type:** `_laptopcontrol._tcp.local.`
- **TXT Records:**
  - `version=1.0.0`
  - `agent_id=<uuid>`
  - `agent_name=<hostname>`

## 2. REST Endpoints (Pairing & Health)

Base URL: `http://<laptop-lan-ip>:<port>` (Default port: `8765`, local Wi-Fi only).

### `GET /api/v1/health`
Returns agent health and version without exposing sensitive data.
```json
{
  "status": "ok",
  "agent_version": "0.1.0",
  "protocol_version": "1.0.0"
}
```

### `POST /api/v1/pair/request`
Submits an Android device's pairing request against an active one-time QR challenge.
- **Request:**
```json
{
  "pairing_id": "uuid",
  "challenge": "base64url-string",
  "device_name": "Pixel 8",
  "device_model": "Google Pixel 8",
  "public_key": "base64-ed25519-raw-32-bytes",
  "proof": "base64-ed25519-signature-over-challenge"
}
```
- **Response (`200 OK`):**
```json
{
  "pairing_id": "uuid",
  "status": "awaiting_confirmation",
  "expires_at": "2026-12-23T05:05:00Z"
}
```
- **Errors:** `400` (invalid signature/malformed), `404` (unknown pairing), `409` (already used), `410` (expired), `429` (rate limited).

### `GET /api/v1/pair/status/{pairing_id}`
Polled by the Android app while waiting for the Windows user to approve or reject the pairing request.
- **Response (`200 OK`):**
```json
{
  "pairing_id": "uuid",
  "status": "approved",
  "device_id": "uuid-when-approved",
  "agent_id": "uuid",
  "agent_name": "MY-LAPTOP"
}
```

## 3. WebSocket Protocol (`/ws/v1`)

All WebSocket frames are UTF-8 JSON conforming to `shared/protocol/schema.json`:

```json
{
  "type": "string",
  "version": "1.0.0",
  "message_id": "uuid-v4",
  "session_id": "uuid-v4-or-null",
  "timestamp": "2026-12-23T05:00:00Z",
  "payload": {},
  "error": null
}
```

### Authentication Handshake
1. **Server -> Client (`auth.challenge`)**:
   `payload`: `{ "nonce": "<base64-32-bytes>", "agent_id": "<uuid>", "agent_name": "<hostname>" }`
2. **Client -> Server (`auth.response`)**:
   `payload`: `{ "device_id": "<uuid>", "nonce": "<base64-32-bytes>", "signature": "<base64-ed25519-sig>" }`
   Signature is computed over UTF-8 bytes of `"<nonce>|<device_id>"`.
3. **Server -> Client (`auth.ok`)**:
   `session_id`: `"<new-session-uuid>"`
   `payload`: `{ "session_id": "<new-session-uuid>", "device_id": "<uuid>", "agent_version": "0.1.0" }`
4. **Server -> Client (`auth.error`)** (on failure, followed by close `4001`/`4003`):
   `error`: `{ "code": "AUTH_FAILED", "message": "Authentication failed", "retryable": false }`

### Operational Messages (Authenticated Session Required)
- **`ping` / `pong`**: Heartbeat keepalive (`payload: {}`).
- **`system.status.get`** (Client -> Server): Requests current laptop telemetry (`payload: {}`).
- **`system.status`** (Server -> Client):
  ```json
  {
    "device_name": "MY-LAPTOP",
    "windows_version": "Windows 11 (10.0.26300)",
    "cpu_percent": 18.4,
    "ram_percent": 52.1,
    "ram_used_gb": 16.7,
    "ram_total_gb": 32.0,
    "battery_percent": 84.0,
    "is_charging": true,
    "connection_status": "connected",
    "agent_version": "0.1.0"
  }
  ```
- **`session.close`** (Client -> Server): Cleanly terminates the session.
- **`session.closed`** (Server -> Client): Confirms session termination before closing socket.
- **`error`** (Server -> Client): Safe validation or rate-limit error response.
