# LaptopControl — Phase 8 SQLite-to-MongoDB Mapping

**Source SQLite Schema Version:** 6 (upgrading to 7 with local outbox/checkpoint/conflict tables)

---

## 1. Table-by-Table Mapping & Conflict Policy

| # | SQLite Table | MongoDB Collection | Sync Direction | Identifier Strategy | Conflict Resolution Policy |
|---:|---|---|---|---|---|
| 1 | `settings` | `settings` | Bidirectional | `key` + `sync_id` | Higher `version` wins; tie-breaker newer `updated_at` |
| 2 | `devices` | `devices` | Bidirectional | `id` (UUID) | **`revoked` status always wins** over `active`; else newer `last_seen_at` |
| 3 | `pairing_requests` | `pairing_requests` | Windows -> Cloud | `id` (UUID) | Terminal state (`approved`/`rejected`/`expired`) wins over `awaiting_approval` |
| 4 | `sessions` | `sessions` | Windows -> Cloud | `id` (UUID) | `closed` state wins over `active`; else newer `last_activity_at` |
| 5 | `connection_events` | `connection_events` | Windows -> Cloud | `sync_id` (UUID) + `sqlite_id` | Append-only (idempotent upsert by `sync_id`, no overwrite) |
| 6 | `applications` | `applications` | Windows -> Cloud | `id` (SHA-1 app ID) | Higher `version` / newer `updated_at` |
| 7 | `application_events` | `application_events` | Windows -> Cloud | `sync_id` + `sqlite_id` | Append-only (idempotent) |
| 8 | `terminal_directories` | *(Local-only default)* | Policy-gated | `id` | Local Windows only (contains filesystem paths) |
| 9 | `terminal_sessions` | *(Local-only default)* | Policy-gated | `id` | Local Windows only |
| 10 | `terminal_commands` | *(Local-only default)* | Policy-gated | `id` | Local Windows only |
| 11 | `terminal_events` | *(Local-only default)* | Policy-gated | `sync_id` + `sqlite_id` | Local Windows only |
| 12 | `antigravity_projects` | `antigravity_projects` | Windows -> Cloud | `id` | Higher `version` / newer `updated_at` |
| 13 | `antigravity_tasks` | `antigravity_tasks` | Bidirectional | `id` | Windows execution state authoritative (`running`/`completed` > `queued`) |
| 14 | `antigravity_queue` | `antigravity_queue` | Windows -> Cloud | `id` | Windows queue coordinator authoritative |
| 15 | `antigravity_events` | `antigravity_events` | Windows -> Cloud | `sync_id` + `sqlite_id` | Append-only (idempotent) |
| 16 | `media_items` | `media_items` | Windows -> Cloud | `id` | Metadata only; `deleted` tombstone wins |
| 17 | `media_events` | `media_events` | Windows -> Cloud | `sync_id` + `sqlite_id` | Append-only (idempotent) |
| 18 | `approved_directories` | *(Local-only default)* | Policy-gated | `dir_id` | Local Windows only (filesystem roots) |
| 19 | `file_transfer_sessions` | *(Local-only default)* | Policy-gated | `transfer_id` | Local Windows only |
| 20 | `file_operation_events` | *(Local-only default)* | Policy-gated | `sync_id` + `sqlite_id` | Local Windows only |
| 21 | `schema_migrations` | *(Internal SQLite)* | Not synced | `version` | Local SQLite migration tracker |
| 22 | `sqlite_sequence` | *(Internal SQLite)* | Not synced | `name` | Local SQLite autoincrement tracker |
