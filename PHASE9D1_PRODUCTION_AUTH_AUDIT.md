# LaptopControl — Phase 9D.1 Production Authentication Storage Audit

**Project Root:** `C:\Users\haras\Desktop\AI_agent\app_control\LaptopControl`
**Production API:** `https://laptopcontrol-api.onrender.com`
**Mode:** Read-Only Audit (no source code, SQLite, or MongoDB Atlas modifications)

---

## 1. Root Cause
In `windows_agent/agent/connection/server.py`, `AgentRuntime.create()` unconditionally instantiates SQLite repositories (`SettingsRepository(db)`, `DeviceRepository(db)`, `PairingRepository(db)`, `SessionRepository(db)`, `ConnectionEventRepository(db)`), even when `cfg.db_backend == "mongodb"` and `MONGODB_URI` is configured on Render.

As a result, `require_authenticated_device` queries Render's ephemeral, empty local SQLite database for `x_device_id` and `x_session_id` instead of MongoDB Atlas (`laptopcontrol.devices` and `laptopcontrol.sessions`), causing valid paired devices to receive `401 UNKNOWN_DEVICE`.

---

## 2. Current Authentication Sequence
1. **Windows Pairing:** `PairingService` creates a challenge (`pairing_requests` in Windows SQLite), Android signs the challenge with its Ed25519 private key (stored in `flutter_secure_storage`), Windows user approves, and `DeviceRepository.create_or_reactivate()` writes the device (`public_key`, `key_fingerprint`, `status='active'`) to Windows SQLite.
2. **Session Creation:** Android connects to `/ws/v1`, sends Ed25519-signed auth message, and `WebSocketSessionManager` creates an active session via `SessionRepository.create()` in Windows SQLite.
3. **Request Signing:** Android signs `"{METHOD}|{PATH}|{ISO_TIMESTAMP}|{SESSION_ID}"` with its Ed25519 private key and sends headers `X-Device-Id`, `X-Session-Id`, `X-Timestamp`, `X-Signature`.
4. **Render Authentication (`require_authenticated_device`):**
   - Validates all 4 headers are present (`401 AUTH_REQUIRED`).
   - Looks up `runtime.device_repo.get_by_id(x_device_id)` -> **hits Render's empty SQLite** (`401 UNKNOWN_DEVICE`).
   - Checks `device.status == "active"` (`403 DEVICE_REVOKED`).
   - Looks up `runtime.session_repo.get_by_id(x_session_id)` (`401 INVALID_SESSION`).
   - Checks timestamp skew `<= 120s` (`401 TIMESTAMP_EXPIRED`).
   - Verifies Ed25519 signature (`401 INVALID_SIGNATURE`) and touches `session.last_activity_at`.

---

## 3. Exact SQLite Dependencies in Auth Path
- `AgentRuntime.create()` (`windows_agent/agent/connection/server.py:169-175`): Hardcodes `SettingsRepository(db)`, `DeviceRepository(db)`, `PairingRepository(db)`, `SessionRepository(db)`, `ConnectionEventRepository(db)`.
- `PairingService` (`agent/pairing/service.py`): Depends on `DeviceRepository`, `PairingRepository`, `ConnectionEventRepository`.
- `WebSocketSessionManager` (`agent/connection/ws_manager.py`): Depends on `DeviceRepository`, `SessionRepository`, `ConnectionEventRepository`.
- `InputControlManager`, `TerminalManager`, `AntigravityTaskManager`, `MediaService`: Accept `device_repo` and `session_repo` (duck-typed).

---

## 4. Existing MongoDB Repository Capabilities (`mongo_repositories.py`)
`windows_agent/agent/database/mongo_repositories.py` already implements:
- `MongoSettingsRepository` (`get`, `set`, `get_or_create_agent_id`)
- `MongoDeviceRepository` (`get_by_id`, `get_by_fingerprint`, `list_all`, `create_or_reactivate`, `touch_last_seen`, `revoke`)
- `MongoPairingRepository` (`create_challenge`, `get`, `mark_awaiting_approval`, `resolve`, `list_awaiting_approval`)
- `MongoSessionRepository` (`create`, `get_by_id`, `touch`, `close`, `close_for_device`)
- `MongoConnectionEventRepository` (`log`, `list_recent`)

All 5 classes return the exact same dataclasses (`DeviceRecord`, `PairingRequestRecord`, `SessionRecord`, `ConnectionEventRecord`) as the SQLite repositories.

---

## 5. Security Risks & Requirements Preserved
- **Private Keys:** Ed25519 private keys remain exclusively in Android `flutter_secure_storage`; MongoDB stores only `public_key` and `key_fingerprint`.
- **Signature & Replay Protection:** Ed25519 signature verification and 120-second timestamp skew window remain mandatory.
- **Revocation & Session Expiry:** `device.status != "active"` (`403 DEVICE_REVOKED`) and `session.status != "active"` (`401 INVALID_SESSION`) remain enforced against the shared store.
- **No Unauthenticated Sync / No Direct Flutter MongoDB:** All `/api/v1/sync/*` endpoints remain protected by `require_authenticated_device`.

---

## 6. Recommended Architecture
1. **Shared Production Store on Render (`cfg.db_backend == "mongodb"`):**
   - When `cfg.db_backend == "mongodb"` and `mongo_manager` is configured, `AgentRuntime.create()` wires `MongoSettingsRepository`, `MongoDeviceRepository`, `MongoPairingRepository`, `MongoSessionRepository`, and `MongoConnectionEventRepository` using `mongo_manager.db` (while keeping SQLite `db` for local-only `sync_outbox` / `sync_checkpoints`).
2. **Local-First Windows Agent + Real-Time Outbox Enqueue:**
   - On Windows (`cfg.db_backend == "sqlite"` or hybrid local mode), local pairing/revocation and session creation/closure remain in SQLite **and** enqueue `devices` / `sessions` / `connection_events` updates into `sync_outbox` so MongoDB Atlas receives newly paired devices and active sessions automatically.
3. **Optional Protocol/Typing Abstraction:**
   - Define lightweight `typing.Protocol` interfaces in `repositories.py` (or `auth_store.py`) so both SQLite and MongoDB repositories satisfy static type checking cleanly.

---

## 7. Required Source-Code Changes (For Next Phase)
1. `windows_agent/agent/connection/server.py`: Select MongoDB repositories in `AgentRuntime.create()` when `cfg.db_backend == "mongodb"` and `mongo_manager` is connected; wire outbox enqueue hooks on device pair/revoke and session create/close.
2. `windows_agent/agent/database/mongo_repositories.py`: Verify `MongoSessionRepository` and `MongoDeviceRepository` handle `status` / `revoked_at` / `closed_at` identically to SQLite (including optional idle session expiry check).
3. `windows_agent/tests/`: Add unit & integration tests verifying `require_authenticated_device` succeeds against `MongoDeviceRepository` + `MongoSessionRepository`, enforces `403` on revoked devices and `401` on closed/expired sessions or bad signatures.

---

## 8. Migration Compatibility Considerations
- Historical migration (`692` rows) has already populated `devices` (`1` active device) and `sessions` (`62` historical sessions) in MongoDB Atlas with matching UUID `id` fields.
- Any new device paired or session opened on Windows after historical migration must be synced via `sync_outbox` (or `migrate_sqlite_to_mongo`) so Render can authenticate it immediately.

---

## 9. Test & Rollback Plan
- **Test Plan:** Mock/in-memory MongoDB auth tests in `pytest`, live Render `POST /api/v1/sync/*` verification with a synced test/paired session, Flutter `SyncStatusScreen` test against Render, and full Phase 1–9 regression (`49/49` pytest, `26/26` Flutter).
- **Rollback Plan:** Set `LAPTOPCONTROL_DB_BACKEND=sqlite` (or revert `AgentRuntime.create()` wiring) to restore pure SQLite auth with zero data loss.
