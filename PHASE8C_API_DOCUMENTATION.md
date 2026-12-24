# LaptopControl — Phase 8C Sync & Health API Documentation

All `/api/v1/sync/*` endpoints require Ed25519 authentication (`X-Device-Id`, `X-Session-Id`, `X-Timestamp`, `X-Signature`).

---

## 1. Health Endpoints
- **`GET /health`** & **`GET /api/v1/health`** (Public health probe for Render)
  - Response: `{ "status": "ok"|"degraded", "environment": "...", "database_backend": "sqlite"|"mongodb", "sqlite_ok": true, "mongo_connected": true|false, "agent_version": "...", "protocol_version": "1.0.0" }`

## 2. Synchronization Endpoints (`/api/v1/sync/*`)
- **`GET /api/v1/sync/status`**: Returns `online`, `database_backend`, `pending_count`, `failed_count`, `synced_count`, `conflict_count`, `last_synced_at`, `last_error`, `checkpoints`.
- **`POST /api/v1/sync/push`**: Accepts `{ "items": [SyncPushItem] }` and returns `{ "accepted", "duplicates", "conflicts", "failed", "results" }`. Returns `403` for restricted local-only entities and `503` if MongoDB is unavailable.
- **`GET /api/v1/sync/pull/{entity_type}?since=&limit=100`**: Incremental pull of cloud records updated after `since`, updating `sync_checkpoints`.
- **`GET /api/v1/sync/checkpoints`**: Returns per-entity synchronization checkpoints.
- **`GET /api/v1/sync/conflicts?limit=50`**: Returns recorded conflict resolutions from `sync_conflicts`.
- **`POST /api/v1/sync/retry`**: Re-queues `failed` outbox items to `pending`, executes `sync_once()`, and returns the updated status.
