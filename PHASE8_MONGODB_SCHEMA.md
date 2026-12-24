# LaptopControl — Phase 8 MongoDB Atlas Collection Schema

**Database Name:** `laptopcontrol` (configurable via `MONGODB_DB_NAME`)
**Connection Secret:** `MONGODB_URI` (environment variable only; never committed)

---

## 1. Common Document Envelope Fields
All synchronized collections include:
- `sync_id` (`string`, UUID v4, unique index) — stable cross-device identifier
- `agent_id` (`string`) — originating Windows agent UUID
- `version` (`int`, >= 1) — optimistic concurrency / conflict detection version
- `updated_at` (`string`, ISO-8601 UTC)
- `deleted_at` (`string | null`, ISO-8601 UTC tombstone for soft deletes)

---

## 2. Core Synchronized Collections & Indexes

| Collection | Natural / Unique Key(s) | Query Indexes | Sync Scope |
|---|---|---|---|
| `settings` | `key` (unique) | `updated_at` | Bidirectional (LWW by `version`/`updated_at`) |
| `devices` | `id` (unique), `key_fingerprint` (unique) | `status`, `agent_id` | Bidirectional (revocation wins) |
| `pairing_requests` | `id` (unique) | `status + expires_at` | Upload / State-machine |
| `sessions` | `id` (unique) | `device_id + status` | Upload / Closed-wins |
| `connection_events` | `sync_id` (unique), `sqlite_id` (unique sparse) | `created_at DESC` | Append-only |
| `applications` | `id` (unique) | `is_approved + display_name` | Upload from Windows |
| `application_events` | `sync_id` (unique), `sqlite_id` (unique sparse) | `created_at DESC` | Append-only |
| `antigravity_projects` | `id` (unique), `path` (unique) | `is_active` | Metadata sync (paths redacted on cloud if policy set) |
| `antigravity_tasks` | `id` (unique) | `status + queue_position` | Bidirectional status/queue |
| `antigravity_queue` | `id` (unique) | — | Upload from Windows |
| `antigravity_events` | `sync_id` (unique), `sqlite_id` (unique sparse) | `created_at DESC` | Append-only |
| `media_items` | `id` (unique), `filename` (unique) | `status`, `media_type + created_at DESC` | Metadata only (binaries stay local) |
| `media_events` | `sync_id` (unique), `sqlite_id` (unique sparse) | `timestamp DESC` | Append-only |
| `sync_checkpoints` | `agent_id + collection` (unique) | `updated_at` | Cloud sync cursor state |
| `sync_conflicts` | `conflict_id` (unique) | `resolved + created_at DESC` | Conflict audit log |

*(Local-only operational tables `terminal_directories`, `terminal_sessions`, `terminal_commands`, `terminal_events`, `approved_directories`, `file_transfer_sessions`, and `file_operation_events` are excluded from automatic cloud sync by default for security, unless explicitly enabled by policy.)*
