# LaptopControl — Phase 8 Synchronization Engine Design

---

## 1. Transactional Outbox Pattern (Local-First)
1. Every local mutation (e.g., device paired/revoked, setting updated, session created/closed, event logged) writes to its SQLite table **and** inserts an entry into `sync_outbox` inside the **same SQLite transaction** (`with db.transaction():`).
2. Each `sync_outbox` row contains:
   - `outbox_id` (`TEXT PK`, UUID v4)
   - `entity_type` (`TEXT`, e.g., `devices`, `settings`, `sessions`, `connection_events`)
   - `entity_id` (`TEXT`, stable UUID or key)
   - `sync_id` (`TEXT`, idempotency UUID)
   - `operation` (`upsert` | `delete`)
   - `payload_json` (`TEXT`)
   - `version` (`INTEGER`)
   - `status` (`pending` | `in_flight` | `synced` | `failed` | `conflict`)
   - `retry_count` (`INTEGER`)
   - `next_retry_at` (`TEXT`, ISO-8601 UTC)
   - `last_error` (`TEXT`)
   - `created_at`, `updated_at`, `synced_at`

---

## 2. Synchronization Lifecycle & Recovery
1. **Startup Recovery:** On agent boot, any `sync_outbox` rows left in `in_flight` (e.g., from an unexpected crash) are reset to `pending`.
2. **Connectivity Detection:** Periodic probe (`MongoDatabaseManager.ping()` or backend `/health` check) detects offline -> online transitions and triggers an immediate sync pass.
3. **Batch Push with Idempotency:** Pending rows where `next_retry_at <= now` are sent in chronological order with `sync_id` as the idempotency key. MongoDB uses `update_one({"sync_id": ...}, ..., upsert=True)` so retries never create duplicates.
4. **Exponential Backoff:** Failed attempts increment `retry_count` and compute `next_retry_at = now + min(300s, 2^retry_count * 2s)`. After `max_retries` (default `8`), status moves to `failed` until manual retry or connectivity reset.
5. **Tombstones (Deletions):** Deleting a synced entity records `operation='delete'` with `deleted_at` timestamp in `sync_outbox` and propagates `deleted_at` to MongoDB rather than silently dropping records.
6. **Checkpoints & Pull:** `sync_checkpoints` stores `last_pulled_at` per `entity_type`. Cloud changes newer than `last_pulled_at` are pulled and evaluated against local `version` and entity conflict policies.
7. **Conflict Detection:** If both local and cloud have un-synced modifications (`cloud.version != expected_base_version`), the engine applies the entity's conflict policy (e.g., `revoked` wins for `devices`, `closed` wins for `sessions`, higher `version`/`updated_at` for `settings`) and logs the resolution in `sync_conflicts`.
