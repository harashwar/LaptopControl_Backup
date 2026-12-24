# Database Schema (SQLite)

Database uses WAL mode (`PRAGMA journal_mode=WAL;`) and foreign key enforcement (`PRAGMA foreign_keys=ON;`).

## Tables

### 1. `schema_migrations`
Tracks applied SQL migrations.
- `version` INTEGER PRIMARY KEY
- `applied_at` TEXT NOT NULL

### 2. `devices`
Registered paired Android devices.
- `id` TEXT PRIMARY KEY (UUID)
- `device_name` TEXT NOT NULL
- `device_model` TEXT
- `public_key` TEXT NOT NULL (Base64 raw 32-byte Ed25519 public key)
- `key_fingerprint` TEXT NOT NULL UNIQUE (SHA-256 hex of public key)
- `credential_ref` TEXT NOT NULL (e.g., `ed25519_pub:<fingerprint>`)
- `status` TEXT NOT NULL CHECK (`status IN ('active', 'revoked')`)
- `paired_at` TEXT NOT NULL
- `last_seen_at` TEXT
- `revoked_at` TEXT

### 3. `pairing_requests`
Short-lived one-time pairing challenges.
- `id` TEXT PRIMARY KEY (UUID)
- `challenge_hash` TEXT NOT NULL (SHA-256 hex of one-time challenge; raw challenge is not persisted)
- `status` TEXT NOT NULL CHECK (`status IN ('pending', 'awaiting_confirmation', 'approved', 'rejected', 'expired')`)
- `device_name` TEXT
- `device_model` TEXT
- `pending_public_key` TEXT
- `device_id` TEXT REFERENCES `devices(id)` ON DELETE SET NULL
- `created_at` TEXT NOT NULL
- `expires_at` TEXT NOT NULL
- `resolved_at` TEXT

### 4. `sessions`
Authenticated WebSocket connection sessions.
- `id` TEXT PRIMARY KEY (UUID)
- `device_id` TEXT NOT NULL REFERENCES `devices(id)` ON DELETE CASCADE
- `remote_ip` TEXT
- `status` TEXT NOT NULL CHECK (`status IN ('active', 'closed', 'revoked', 'disconnected')`)
- `created_at` TEXT NOT NULL
- `last_activity_at` TEXT NOT NULL
- `closed_at` TEXT

### 5. `settings`
Key-value agent configuration.
- `key` TEXT PRIMARY KEY
- `value` TEXT NOT NULL
- `updated_at` TEXT NOT NULL

### 6. `connection_events`
Audit log of pairing, authentication, session, and revocation events.
- `id` INTEGER PRIMARY KEY AUTOINCREMENT
- `event_type` TEXT NOT NULL
- `device_id` TEXT REFERENCES `devices(id)` ON DELETE SET NULL
- `session_id` TEXT REFERENCES `sessions(id)` ON DELETE SET NULL
- `remote_ip` TEXT
- `success` INTEGER NOT NULL CHECK (`success IN (0, 1)`)
- `detail` TEXT
- `created_at` TEXT NOT NULL
