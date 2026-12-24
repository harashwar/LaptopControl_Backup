"""Tests for Phase 8C Hybrid Sync Engine, MongoDB integration, Render ASGI, and security."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app
from agent.database.migrate_sqlite_to_mongo import migrate_sqlite_to_mongo
from agent.database.mongo_client import MongoDatabaseManager
from agent.database.repositories import Database
from agent.sync.sync_engine import SyncEngine
from agent.sync.sync_models import SyncPushItem
from agent.sync.sync_policies import SyncPolicyError, resolve_conflict


class _InsertResult:
    def __init__(self, inserted_id: Any) -> None:
        self.inserted_id = inserted_id


class _UpdateResult:
    def __init__(self, upserted_id: Any = None) -> None:
        self.upserted_id = upserted_id


class _Cursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = list(docs)

    def sort(self, field: str, direction: int) -> "_Cursor":
        self._docs.sort(key=lambda d: str(d.get(field, "")), reverse=(direction < 0))
        return self

    def limit(self, n: int) -> "_Cursor":
        self._docs = self._docs[:n]
        return self

    def __iter__(self):
        return iter(self._docs)


class _FakeMongoCollection:
    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []
        self.indexes: list[Any] = []

    def create_index(self, keys, **kwargs) -> str:
        name = "_".join(f"{k}_{v}" for k, v in keys)
        self.indexes.append((keys, kwargs))
        return name

    @staticmethod
    def _matches(doc: dict[str, Any], filt: dict[str, Any]) -> bool:
        for k, v in filt.items():
            if isinstance(v, dict) and "$gt" in v:
                if not (str(doc.get(k, "")) > str(v["$gt"])):
                    return False
            elif doc.get(k) != v:
                return False
        return True

    def find_one(self, filt: dict[str, Any]) -> dict[str, Any] | None:
        for d in self.docs:
            if self._matches(d, filt):
                return dict(d)
        return None

    def find(self, filt: dict[str, Any]) -> _Cursor:
        return _Cursor([dict(d) for d in self.docs if self._matches(d, filt)])

    def insert_one(self, doc: dict[str, Any]) -> _InsertResult:
        copy = dict(doc)
        copy.setdefault("_id", f"id-{len(self.docs) + 1}")
        self.docs.append(copy)
        return _InsertResult(copy["_id"])

    def update_one(self, filt: dict[str, Any], update: dict[str, Any], upsert: bool = False) -> _UpdateResult:
        for idx, d in enumerate(self.docs):
            if self._matches(d, filt):
                if "$set" in update:
                    self.docs[idx].update(update["$set"])
                return _UpdateResult(upserted_id=None)
        if upsert:
            new_doc = dict(filt)
            if "$setOnInsert" in update:
                new_doc.update(update["$setOnInsert"])
            if "$set" in update:
                new_doc.update(update["$set"])
            new_doc.setdefault("_id", f"id-{len(self.docs) + 1}")
            self.docs.append(new_doc)
            return _UpdateResult(upserted_id=new_doc["_id"])
        return _UpdateResult(upserted_id=None)

    def count_documents(self, filt: dict[str, Any]) -> int:
        return sum(1 for d in self.docs if self._matches(d, filt))


class _FakeMongoDB:
    def __init__(self) -> None:
        self._cols: dict[str, _FakeMongoCollection] = {}

    def __getitem__(self, name: str) -> _FakeMongoCollection:
        if name not in self._cols:
            self._cols[name] = _FakeMongoCollection()
        return self._cols[name]

    def command(self, name: str) -> dict[str, Any]:
        return {"ok": 1}


class _FakeMongoClient:
    def __init__(self) -> None:
        self._dbs: dict[str, _FakeMongoDB] = {}
        self.closed = False

    def __getitem__(self, name: str) -> _FakeMongoDB:
        if name not in self._dbs:
            self._dbs[name] = _FakeMongoDB()
        return self._dbs[name]

    def close(self) -> None:
        self.closed = True


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _signed_headers(
    method: str, path: str, device_id: str, session_id: str, priv: Ed25519PrivateKey
) -> dict[str, str]:
    ts = datetime.now(timezone.utc).isoformat()
    msg = f"{method}|{path}|{ts}|{session_id}".encode("utf-8")
    return {
        "X-Device-Id": device_id,
        "X-Session-Id": session_id,
        "X-Timestamp": ts,
        "X-Signature": _b64(priv.sign(msg)),
    }


def test_sync_outbox_offline_recovery_push_duplicate_and_tombstone(tmp_path: Path) -> None:
    db = Database(tmp_path / "sync_test.db")
    fake_client = _FakeMongoClient()
    mgr = MongoDatabaseManager(uri="mongodb+srv://mock", db_name="laptopcontrol", client=fake_client)
    mgr.ensure_indexes()

    engine = SyncEngine(db=db, mongo_manager=mgr, agent_id="agent-1")

    # 1. Policy blocks sensitive local-only entities
    with pytest.raises(SyncPolicyError):
        engine.enqueue_outbox("terminal_commands", "cmd-1", "upsert", {"command_text": "whoami"})

    # 2. Enqueue offline-ready setting + device tombstone
    oid1 = engine.enqueue_outbox(
        "settings",
        "theme",
        "upsert",
        {"key": "theme", "value": "dark"},
        version=2,
        sync_id="sync-setting-1",
    )
    oid2 = engine.enqueue_outbox(
        "media_items",
        "m-1",
        "delete",
        {"id": "m-1", "filename": "shot.png"},
        version=2,
        sync_id="sync-media-del-1",
    )
    assert len(engine.list_outbox(status="pending")) == 2

    # 3. Simulate interrupted in_flight state -> startup recovery resets to pending
    with db.transaction() as conn:
        conn.execute("UPDATE sync_outbox SET status = 'in_flight' WHERE outbox_id = ?", (oid1,))
    assert engine.recover_interrupted() == 1

    # 4. Sync once pushes both items and preserves local outbox records
    res = engine.sync_once()
    assert res == {"processed": 2, "synced": 2, "failed": 0}
    assert len(engine.list_outbox(status="synced")) == 2
    assert fake_client["laptopcontrol"]["settings"].find_one({"key": "theme"})["value"] == "dark"
    assert fake_client["laptopcontrol"]["media_items"].find_one({"id": "m-1"})["deleted_at"] is not None

    # 5. Duplicate sync_id push is deduplicated
    dup_res = engine.push_items_to_cloud(
        [
            SyncPushItem(
                sync_id="sync-setting-1",
                entity_type="settings",
                entity_id="theme",
                operation="upsert",
                version=2,
                payload={"key": "theme", "value": "dark"},
            )
        ]
    )
    assert dup_res.duplicates == 1
    assert dup_res.accepted == 0

    # 6. Incremental pull updates checkpoint
    pull = engine.pull_from_cloud("settings", since="")
    assert len(pull.items) == 1
    cp_row = db.query_one("SELECT last_pulled_at FROM sync_checkpoints WHERE entity_type = 'settings'")
    assert cp_row is not None and cp_row["last_pulled_at"] == pull.next_checkpoint

    # 7. Migration dry-run reads SQLite safely (13 syncable tables by default)
    mig_stats = migrate_sqlite_to_mongo(tmp_path / "sync_test.db", mgr, dry_run=True)
    assert len(mig_stats) == 13


def test_sync_retry_backoff_and_conflict_policies(tmp_path: Path) -> None:
    db = Database(tmp_path / "sync_retry.db")
    engine = SyncEngine(db=db, mongo_manager=None, agent_id="agent-2")

    engine.enqueue_outbox("settings", "k1", "upsert", {"key": "k1", "value": "v1"})
    # Offline sync leaves item pending cleanly
    res = engine.sync_once()
    assert res["processed"] == 0
    assert engine.get_status().pending_count == 1

    # Simulate failed item and retry_failed()
    with db.transaction() as conn:
        conn.execute("UPDATE sync_outbox SET status = 'failed', retry_count = 8")
    assert engine.get_status().failed_count == 1
    assert engine.retry_failed() == 1
    assert engine.get_status().pending_count == 1

    # Conflict policy checks
    winner, policy, _ = resolve_conflict(
        "devices",
        {"id": "d1", "status": "active", "version": 5},
        {"id": "d1", "status": "revoked", "version": 2},
    )
    assert winner == "cloud"
    assert policy == "revocation_wins"

    winner2, policy2, _ = resolve_conflict(
        "sessions",
        {"id": "s1", "status": "active", "version": 3},
        {"id": "s1", "status": "closed", "version": 1},
    )
    assert winner2 == "cloud"
    assert policy2 == "closed_session_wins"


def test_sync_endpoints_auth_and_render_asgi_config(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LAPTOPCONTROL_ENV", "production")
    monkeypatch.setenv("PORT", "9090")
    monkeypatch.setenv("LAPTOPCONTROL_HOST", "0.0.0.0")
    monkeypatch.setenv("LAPTOPCONTROL_DB_PATH", str(tmp_path / "render_prod.db"))
    monkeypatch.setenv("MONGODB_URI", "")

    cfg = AgentConfig.from_env()
    assert cfg.port == 9090
    assert cfg.host == "0.0.0.0"
    assert cfg.is_production is True
    assert cfg.debug is False

    runtime = AgentRuntime.create(cfg)
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Redmi-P8",
        device_model="23076RN4BI",
        public_key=pub_b64,
        key_fingerprint="fp-p8-1",
        credential_ref="cred-p8-1",
    )
    sess = runtime.session_repo.create(device_id=dev.id, remote_ip="10.0.0.5")
    app = create_app(runtime)

    with TestClient(app) as client:
        # Health endpoints (/health and /api/v1/health)
        r_h = client.get("/health")
        assert r_h.status_code == 200
        assert r_h.json()["sqlite_ok"] is True
        assert r_h.json()["environment"] == "production"

        # Unauthenticated sync status rejected
        assert client.get("/api/v1/sync/status").status_code == 401

        # Authenticated sync status & checkpoints
        r_st = client.get(
            "/api/v1/sync/status",
            headers=_signed_headers("GET", "/api/v1/sync/status", dev.id, sess.id, priv),
        )
        assert r_st.status_code == 200
        assert r_st.json()["online"] is False

        # MongoDB unavailable returns safe 503 on push
        r_push = client.post(
            "/api/v1/sync/push",
            headers=_signed_headers("POST", "/api/v1/sync/push", dev.id, sess.id, priv),
            json={"items": []},
        )
        assert r_push.status_code == 503
