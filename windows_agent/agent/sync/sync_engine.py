"""Runtime Hybrid Synchronization Engine (SQLite Outbox <-> MongoDB Atlas)."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from agent.database.mongo_client import MongoDatabaseManager
from agent.database.repositories import Database
from agent.logging_setup import get_logger
from agent.sync.sync_models import (
    SyncConflictItem,
    SyncOutboxRecord,
    SyncPullResponse,
    SyncPushItem,
    SyncPushResponse,
    SyncStatusResponse,
)
from agent.sync.sync_policies import (
    APPEND_ONLY_ENTITIES,
    resolve_conflict,
    validate_sync_entity,
)

logger = get_logger("sync.engine")

MAX_SYNC_RETRIES = 8


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(dt: Optional[datetime] = None) -> str:
    return (dt or _utc_now()).isoformat()


def compute_backoff_seconds(retry_count: int) -> int:
    """Exponential backoff capped at 300 seconds."""
    return min(300, (2 ** max(0, retry_count)) * 2)


class SyncEngine:
    """Manages transactional SQLite outbox, MongoDB sync, retries, checkpoints, and conflicts."""

    def __init__(
        self,
        db: Database,
        mongo_manager: Optional[MongoDatabaseManager] = None,
        *,
        agent_id: str = "local-agent",
        sync_interval_seconds: int = 15,
    ) -> None:
        self._db = db
        self._mongo = mongo_manager
        self._agent_id = agent_id
        self._sync_interval = max(3, sync_interval_seconds)
        self._last_error: str = ""
        self._last_synced_at: str = ""
        self._bg_task: Optional[asyncio.Task] = None
        self._stop_event: Optional[asyncio.Event] = None
        self.recover_interrupted()

    @property
    def is_online(self) -> bool:
        if self._mongo is None or not self._mongo.is_configured:
            return False
        return self._mongo.ping()

    def recover_interrupted(self) -> int:
        """Reset any in_flight outbox rows left by an interrupted process back to pending."""
        now = _utc_iso()
        with self._db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE sync_outbox
                SET status = 'pending', updated_at = ?
                WHERE status = 'in_flight'
                """,
                (now,),
            )
            return int(cur.rowcount or 0)

    def enqueue_outbox(
        self,
        entity_type: str,
        entity_id: str,
        operation: str,
        payload: dict[str, Any],
        *,
        version: int = 1,
        sync_id: Optional[str] = None,
        allow_sensitive: bool = False,
    ) -> str:
        """Record a local mutation into the transactional sync_outbox."""
        clean_type = validate_sync_entity(entity_type, allow_sensitive=allow_sensitive)
        if operation not in ("upsert", "delete"):
            raise ValueError(f"Unsupported outbox operation: {operation}")

        now = _utc_iso()
        outbox_id = str(uuid.uuid4())
        resolved_sync_id = sync_id or str(uuid.uuid4())
        enriched = dict(payload)
        enriched.setdefault("sync_id", resolved_sync_id)
        enriched.setdefault("agent_id", self._agent_id)
        enriched.setdefault("version", version)
        enriched.setdefault("updated_at", now)
        if operation == "delete" and not enriched.get("deleted_at"):
            enriched["deleted_at"] = now

        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO sync_outbox (
                    outbox_id, entity_type, entity_id, sync_id, operation,
                    payload_json, version, status, retry_count, next_retry_at,
                    last_error, created_at, updated_at, synced_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?, '', ?, ?, '')
                """,
                (
                    outbox_id,
                    clean_type,
                    entity_id,
                    resolved_sync_id,
                    operation,
                    json.dumps(enriched, ensure_ascii=False),
                    version,
                    now,
                    now,
                    now,
                ),
            )
        return outbox_id

    def list_outbox(self, status: Optional[str] = None, limit: int = 100) -> list[SyncOutboxRecord]:
        if status:
            rows = self._db.query_all(
                "SELECT * FROM sync_outbox WHERE status = ? ORDER BY created_at ASC LIMIT ?",
                (status, limit),
            )
        else:
            rows = self._db.query_all(
                "SELECT * FROM sync_outbox ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        return [
            SyncOutboxRecord(
                outbox_id=r["outbox_id"],
                entity_type=r["entity_type"],
                entity_id=r["entity_id"],
                sync_id=r["sync_id"],
                operation=r["operation"],
                payload=json.loads(r["payload_json"]),
                version=int(r["version"]),
                status=r["status"],
                retry_count=int(r["retry_count"]),
                next_retry_at=r["next_retry_at"],
                last_error=r["last_error"],
                created_at=r["created_at"],
                updated_at=r["updated_at"],
                synced_at=r["synced_at"],
            )
            for r in rows
        ]

    def _record_conflict(
        self,
        entity_type: str,
        entity_id: str,
        local_ver: int,
        cloud_ver: int,
        policy: str,
        winner: str,
        details: dict[str, Any],
    ) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO sync_conflicts (
                    conflict_id, entity_type, entity_id, local_version, cloud_version,
                    resolution_policy, winner, details_json, resolved, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    str(uuid.uuid4()),
                    entity_type,
                    entity_id,
                    local_ver,
                    cloud_ver,
                    policy,
                    winner,
                    json.dumps(details, ensure_ascii=False),
                    _utc_iso(),
                ),
            )

    def push_items_to_cloud(self, items: list[SyncPushItem]) -> SyncPushResponse:
        """Process incoming push items into MongoDB idempotently with conflict detection."""
        if self._mongo is None or not self._mongo.is_configured:
            raise RuntimeError("MongoDB is not configured")
        database = self._mongo.db

        accepted = 0
        duplicates = 0
        conflicts = 0
        failed = 0
        results: list[dict[str, Any]] = []

        for item in items:
            validate_sync_entity(item.entity_type)

        for item in items:
            try:
                col = database[item.entity_type]
                doc = dict(item.payload)
                doc["sync_id"] = item.sync_id
                doc["entity_id"] = item.entity_id
                doc["version"] = item.version
                doc["updated_at"] = item.updated_at or _utc_iso()
                if item.operation == "delete":
                    doc["deleted_at"] = item.deleted_at or doc["updated_at"]

                # Idempotency check by sync_id
                if col.find_one({"sync_id": item.sync_id}) is not None:
                    duplicates += 1
                    results.append({"sync_id": item.sync_id, "status": "duplicate"})
                    continue

                if item.entity_type in APPEND_ONLY_ENTITIES:
                    res = col.update_one({"sync_id": item.sync_id}, {"$setOnInsert": doc}, upsert=True)
                    if res.upserted_id is not None:
                        accepted += 1
                        results.append({"sync_id": item.sync_id, "status": "accepted"})
                    else:
                        duplicates += 1
                        results.append({"sync_id": item.sync_id, "status": "duplicate"})
                    continue

                # Mutable entity: check for existing record by natural key
                key_field = "dir_id" if item.entity_type == "approved_directories" else (
                    "key" if item.entity_type == "settings" else "id"
                )
                natural_val = doc.get(key_field, item.entity_id)
                doc[key_field] = natural_val
                existing = col.find_one({key_field: natural_val})
                if existing is not None:
                    winner, policy, winning_doc = resolve_conflict(item.entity_type, doc, existing)
                    if winner == "cloud":
                        conflicts += 1
                        self._record_conflict(
                            item.entity_type,
                            str(natural_val),
                            item.version,
                            int(existing.get("version") or 1),
                            policy,
                            "cloud",
                            {"sync_id": item.sync_id},
                        )
                        results.append({"sync_id": item.sync_id, "status": "conflict_cloud_kept", "policy": policy})
                        continue
                    col.update_one({key_field: natural_val}, {"$set": winning_doc}, upsert=True)
                    accepted += 1
                    results.append({"sync_id": item.sync_id, "status": "updated"})
                else:
                    col.insert_one(doc)
                    accepted += 1
                    results.append({"sync_id": item.sync_id, "status": "accepted"})
            except Exception as exc:
                failed += 1
                results.append({"sync_id": item.sync_id, "status": "failed", "error": str(exc)})

        return SyncPushResponse(
            accepted=accepted,
            duplicates=duplicates,
            conflicts=conflicts,
            failed=failed,
            results=results,
        )

    def pull_from_cloud(self, entity_type: str, since: str = "", limit: int = 100) -> SyncPullResponse:
        """Incremental pull of cloud records updated after `since`."""
        validate_sync_entity(entity_type)
        if self._mongo is None or not self._mongo.is_configured:
            raise RuntimeError("MongoDB is not configured")
        col = self._mongo.db[entity_type]
        query = {"updated_at": {"$gt": since}} if since else {}
        docs = list(col.find(query).sort("updated_at", 1).limit(max(1, min(limit, 500))))
        cleaned: list[dict[str, Any]] = []
        next_cp = since
        for d in docs:
            item = {k: v for k, v in d.items() if k != "_id"}
            cleaned.append(item)
            ts = str(item.get("updated_at") or "")
            if ts > next_cp:
                next_cp = ts

        if next_cp:
            with self._db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO sync_checkpoints (entity_type, last_pulled_at, last_pushed_at, updated_at)
                    VALUES (?, ?, '', ?)
                    ON CONFLICT(entity_type) DO UPDATE SET
                        last_pulled_at = excluded.last_pulled_at,
                        updated_at = excluded.updated_at
                    """,
                    (entity_type, next_cp, _utc_iso()),
                )

        return SyncPullResponse(
            entity_type=entity_type,
            since=since,
            next_checkpoint=next_cp,
            items=cleaned,
        )

    def sync_once(self, batch_size: int = 50) -> dict[str, int]:
        """Push due pending outbox entries to MongoDB Atlas (never deletes local records)."""
        now_dt = _utc_now()
        now_iso = _utc_iso(now_dt)
        rows = self._db.query_all(
            """
            SELECT * FROM sync_outbox
            WHERE status = 'pending' AND next_retry_at <= ?
            ORDER BY created_at ASC
            LIMIT ?
            """,
            (now_iso, batch_size),
        )
        if not rows:
            return {"processed": 0, "synced": 0, "failed": 0}

        if not self.is_online:
            self._last_error = "Cloud database unreachable"
            return {"processed": 0, "synced": 0, "failed": 0}

        outbox_ids = [r["outbox_id"] for r in rows]
        with self._db.transaction() as conn:
            for oid in outbox_ids:
                conn.execute(
                    "UPDATE sync_outbox SET status = 'in_flight', updated_at = ? WHERE outbox_id = ?",
                    (now_iso, oid),
                )

        synced_count = 0
        failed_count = 0

        for r in rows:
            oid = r["outbox_id"]
            try:
                payload = json.loads(r["payload_json"])
                push_item = SyncPushItem(
                    sync_id=r["sync_id"],
                    entity_type=r["entity_type"],
                    entity_id=r["entity_id"],
                    operation=r["operation"],
                    version=int(r["version"]),
                    payload=payload,
                    updated_at=str(payload.get("updated_at") or r["updated_at"]),
                    deleted_at=payload.get("deleted_at"),
                )
                res = self.push_items_to_cloud([push_item])
                if res.failed > 0:
                    raise RuntimeError(res.results[0].get("error", "Cloud sync failed"))

                done_iso = _utc_iso()
                with self._db.transaction() as conn:
                    conn.execute(
                        """
                        UPDATE sync_outbox
                        SET status = 'synced', last_error = '', updated_at = ?, synced_at = ?
                        WHERE outbox_id = ?
                        """,
                        (done_iso, done_iso, oid),
                    )
                    conn.execute(
                        """
                        INSERT INTO sync_checkpoints (entity_type, last_pulled_at, last_pushed_at, updated_at)
                        VALUES (?, '', ?, ?)
                        ON CONFLICT(entity_type) DO UPDATE SET
                            last_pushed_at = excluded.last_pushed_at,
                            updated_at = excluded.updated_at
                        """,
                        (r["entity_type"], done_iso, done_iso),
                    )
                self._last_synced_at = done_iso
                self._last_error = ""
                synced_count += 1
            except Exception as exc:
                failed_count += 1
                err_msg = str(exc)[:300]
                self._last_error = err_msg
                retries = int(r["retry_count"]) + 1
                new_status = "failed" if retries >= MAX_SYNC_RETRIES else "pending"
                next_retry = _utc_iso(now_dt + timedelta(seconds=compute_backoff_seconds(retries)))
                with self._db.transaction() as conn:
                    conn.execute(
                        """
                        UPDATE sync_outbox
                        SET status = ?, retry_count = ?, next_retry_at = ?,
                            last_error = ?, updated_at = ?
                        WHERE outbox_id = ?
                        """,
                        (new_status, retries, next_retry, err_msg, _utc_iso(), oid),
                    )

        return {"processed": len(rows), "synced": synced_count, "failed": failed_count}

    def retry_failed(self) -> int:
        """Re-queue failed outbox items for immediate retry."""
        now = _utc_iso()
        with self._db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE sync_outbox
                SET status = 'pending', retry_count = 0, next_retry_at = ?, updated_at = ?
                WHERE status = 'failed'
                """,
                (now, now),
            )
            return int(cur.rowcount or 0)

    def list_conflicts(self, limit: int = 50) -> list[SyncConflictItem]:
        rows = self._db.query_all(
            "SELECT * FROM sync_conflicts ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        return [
            SyncConflictItem(
                conflict_id=r["conflict_id"],
                entity_type=r["entity_type"],
                entity_id=r["entity_id"],
                local_version=int(r["local_version"]),
                cloud_version=int(r["cloud_version"]),
                resolution_policy=r["resolution_policy"],
                winner=r["winner"],
                details=json.loads(r["details_json"] or "{}"),
                resolved=bool(r["resolved"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def get_status(self, database_backend: str = "sqlite") -> SyncStatusResponse:
        counts = {
            r["status"]: int(r["cnt"])
            for r in self._db.query_all(
                "SELECT status, COUNT(*) AS cnt FROM sync_outbox GROUP BY status"
            )
        }
        conflict_row = self._db.query_one("SELECT COUNT(*) AS cnt FROM sync_conflicts")
        cp_rows = self._db.query_all("SELECT entity_type, last_pushed_at, last_pulled_at FROM sync_checkpoints")
        checkpoints = {
            r["entity_type"]: r["last_pushed_at"] or r["last_pulled_at"]
            for r in cp_rows
        }
        last_row = self._db.query_one(
            "SELECT MAX(synced_at) AS last_ts FROM sync_outbox WHERE status = 'synced'"
        )
        last_ts = (last_row["last_ts"] if last_row and last_row["last_ts"] else "") or self._last_synced_at
        return SyncStatusResponse(
            online=self.is_online,
            database_backend=database_backend,
            pending_count=counts.get("pending", 0) + counts.get("in_flight", 0),
            failed_count=counts.get("failed", 0),
            synced_count=counts.get("synced", 0),
            conflict_count=int(conflict_row["cnt"]) if conflict_row else 0,
            last_synced_at=last_ts,
            last_error=self._last_error,
            checkpoints=checkpoints,
        )

    def start_background_sync(self, loop: asyncio.AbstractEventLoop) -> None:
        if self._bg_task is not None and not self._bg_task.done():
            return
        self._stop_event = asyncio.Event()

        async def _worker() -> None:
            while self._stop_event and not self._stop_event.is_set():
                try:
                    await asyncio.to_thread(self.sync_once)
                except Exception as exc:
                    logger.warning("Background sync iteration error", extra={"extra_data": {"error": str(exc)}})
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=self._sync_interval)
                except asyncio.TimeoutError:
                    continue

        self._bg_task = loop.create_task(_worker())

    async def stop_background_sync(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._bg_task is not None:
            try:
                await asyncio.wait_for(self._bg_task, timeout=3.0)
            except Exception:
                self._bg_task.cancel()
            self._bg_task = None
