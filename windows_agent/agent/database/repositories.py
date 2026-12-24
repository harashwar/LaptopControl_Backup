"""SQLite database manager and typed repositories."""

from __future__ import annotations

import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from agent.database.migrations import apply_migrations


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class DeviceRecord:
    id: str
    device_name: str
    device_model: Optional[str]
    public_key: str
    key_fingerprint: str
    credential_ref: str
    status: str
    paired_at: str
    last_seen_at: Optional[str]
    revoked_at: Optional[str]


@dataclass(frozen=True)
class PairingRequestRecord:
    id: str
    challenge_hash: str
    status: str
    device_name: Optional[str]
    device_model: Optional[str]
    pending_public_key: Optional[str]
    device_id: Optional[str]
    created_at: str
    expires_at: str
    resolved_at: Optional[str]


@dataclass(frozen=True)
class SessionRecord:
    id: str
    device_id: str
    remote_ip: Optional[str]
    status: str
    created_at: str
    last_activity_at: str
    closed_at: Optional[str]


@dataclass(frozen=True)
class ConnectionEventRecord:
    id: int
    event_type: str
    device_id: Optional[str]
    session_id: Optional[str]
    remote_ip: Optional[str]
    success: bool
    detail: Optional[str]
    created_at: str


class Database:
    """Thread-safe SQLite connection wrapper with transaction support."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            isolation_level=None,
        )
        self._conn.row_factory = sqlite3.Row
        apply_migrations(self._conn)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Execute a block inside an explicit SQLite transaction."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def query_one(self, sql: str, params: tuple = ()) -> Optional[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    def query_all(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params)

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class SettingsRepository:
    """Key-value settings persistence."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def get(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self.db.query_one("SELECT value FROM settings WHERE key = ?", (key,))
        return str(row["value"]) if row is not None else default

    def set(self, key: str, value: str) -> None:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, now),
            )

    def get_or_create_agent_id(self) -> str:
        existing = self.get("agent_id")
        if existing:
            return existing
        agent_id = str(uuid.uuid4())
        self.set("agent_id", agent_id)
        return agent_id


class DeviceRepository:
    """CRUD and revocation for paired Android devices."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> DeviceRecord:
        return DeviceRecord(
            id=row["id"],
            device_name=row["device_name"],
            device_model=row["device_model"],
            public_key=row["public_key"],
            key_fingerprint=row["key_fingerprint"],
            credential_ref=row["credential_ref"],
            status=row["status"],
            paired_at=row["paired_at"],
            last_seen_at=row["last_seen_at"],
            revoked_at=row["revoked_at"],
        )

    def create_or_reactivate(
        self,
        device_name: str,
        device_model: Optional[str],
        public_key: str,
        key_fingerprint: str,
        credential_ref: str,
    ) -> DeviceRecord:
        now = utc_now_iso()
        existing = self.get_by_fingerprint(key_fingerprint)
        with self.db.transaction() as conn:
            if existing is not None:
                conn.execute(
                    """
                    UPDATE devices
                    SET device_name = ?, device_model = ?, public_key = ?,
                        credential_ref = ?, status = 'active', paired_at = ?, revoked_at = NULL
                    WHERE id = ?
                    """,
                    (device_name, device_model, public_key, credential_ref, now, existing.id),
                )
                device_id = existing.id
            else:
                device_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO devices (
                        id, device_name, device_model, public_key, key_fingerprint,
                        credential_ref, status, paired_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'active', ?)
                    """,
                    (
                        device_id,
                        device_name,
                        device_model,
                        public_key,
                        key_fingerprint,
                        credential_ref,
                        now,
                    ),
                )
        record = self.get_by_id(device_id)
        assert record is not None
        return record

    def get_by_id(self, device_id: str) -> Optional[DeviceRecord]:
        row = self.db.query_one("SELECT * FROM devices WHERE id = ?", (device_id,))
        return self._row_to_record(row) if row is not None else None

    def get_by_fingerprint(self, fingerprint: str) -> Optional[DeviceRecord]:
        row = self.db.query_one(
            "SELECT * FROM devices WHERE key_fingerprint = ?", (fingerprint,)
        )
        return self._row_to_record(row) if row is not None else None

    def list_all(self) -> list[DeviceRecord]:
        rows = self.db.query_all("SELECT * FROM devices ORDER BY paired_at DESC")
        return [self._row_to_record(r) for r in rows]

    def touch_last_seen(self, device_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE devices SET last_seen_at = ? WHERE id = ?",
                (utc_now_iso(), device_id),
            )

    def revoke(self, device_id: str) -> bool:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE devices
                SET status = 'revoked', revoked_at = ?
                WHERE id = ? AND status = 'active'
                """,
                (now, device_id),
            )
            conn.execute(
                """
                UPDATE sessions
                SET status = 'revoked', closed_at = ?
                WHERE device_id = ? AND status = 'active'
                """,
                (now, device_id),
            )
            return cur.rowcount > 0


class PairingRepository:
    """Persistence for one-time QR pairing requests."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> PairingRequestRecord:
        return PairingRequestRecord(
            id=row["id"],
            challenge_hash=row["challenge_hash"],
            status=row["status"],
            device_name=row["device_name"],
            device_model=row["device_model"],
            pending_public_key=row["pending_public_key"],
            device_id=row["device_id"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
            resolved_at=row["resolved_at"],
        )

    def create(self, pairing_id: str, challenge_hash: str, expires_at: str) -> PairingRequestRecord:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO pairing_requests (id, challenge_hash, status, created_at, expires_at)
                VALUES (?, ?, 'pending', ?, ?)
                """,
                (pairing_id, challenge_hash, now, expires_at),
            )
        rec = self.get_by_id(pairing_id)
        assert rec is not None
        return rec

    def get_by_id(self, pairing_id: str) -> Optional[PairingRequestRecord]:
        row = self.db.query_one("SELECT * FROM pairing_requests WHERE id = ?", (pairing_id,))
        return self._row_to_record(row) if row is not None else None

    def mark_awaiting_confirmation(
        self,
        pairing_id: str,
        device_name: str,
        device_model: Optional[str],
        public_key: str,
    ) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE pairing_requests
                SET status = 'awaiting_confirmation',
                    device_name = ?,
                    device_model = ?,
                    pending_public_key = ?
                WHERE id = ? AND status = 'pending'
                """,
                (device_name, device_model, public_key, pairing_id),
            )

    def mark_approved(self, pairing_id: str, device_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE pairing_requests
                SET status = 'approved', device_id = ?, resolved_at = ?
                WHERE id = ?
                """,
                (device_id, utc_now_iso(), pairing_id),
            )

    def mark_rejected(self, pairing_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE pairing_requests
                SET status = 'rejected', resolved_at = ?
                WHERE id = ?
                """,
                (utc_now_iso(), pairing_id),
            )

    def mark_expired(self, pairing_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE pairing_requests
                SET status = 'expired', resolved_at = ?
                WHERE id = ? AND status IN ('pending', 'awaiting_confirmation')
                """,
                (utc_now_iso(), pairing_id),
            )

    def list_awaiting_confirmation(self) -> list[PairingRequestRecord]:
        rows = self.db.query_all(
            """
            SELECT * FROM pairing_requests
            WHERE status = 'awaiting_confirmation'
            ORDER BY created_at DESC
            """
        )
        return [self._row_to_record(r) for r in rows]


class SessionRepository:
    """Persistence for authenticated WebSocket sessions."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> SessionRecord:
        return SessionRecord(
            id=row["id"],
            device_id=row["device_id"],
            remote_ip=row["remote_ip"],
            status=row["status"],
            created_at=row["created_at"],
            last_activity_at=row["last_activity_at"],
            closed_at=row["closed_at"],
        )

    def create(self, device_id: str, remote_ip: Optional[str]) -> SessionRecord:
        session_id = str(uuid.uuid4())
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO sessions (id, device_id, remote_ip, status, created_at, last_activity_at)
                VALUES (?, ?, ?, 'active', ?, ?)
                """,
                (session_id, device_id, remote_ip, now, now),
            )
        rec = self.get_by_id(session_id)
        assert rec is not None
        return rec

    def get_by_id(self, session_id: str) -> Optional[SessionRecord]:
        row = self.db.query_one("SELECT * FROM sessions WHERE id = ?", (session_id,))
        return self._row_to_record(row) if row is not None else None

    def touch(self, session_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE sessions SET last_activity_at = ? WHERE id = ?",
                (utc_now_iso(), session_id),
            )

    def close(self, session_id: str, status: str = "closed") -> None:
        if status not in ("closed", "revoked", "disconnected"):
            status = "closed"
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET status = ?, closed_at = ?
                WHERE id = ? AND status = 'active'
                """,
                (status, utc_now_iso(), session_id),
            )

    def list_active(self) -> list[SessionRecord]:
        rows = self.db.query_all(
            "SELECT * FROM sessions WHERE status = 'active' ORDER BY created_at DESC"
        )
        return [self._row_to_record(r) for r in rows]


class ConnectionEventRepository:
    """Audit log repository for connection and security events."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def log(
        self,
        event_type: str,
        success: bool,
        device_id: Optional[str] = None,
        session_id: Optional[str] = None,
        remote_ip: Optional[str] = None,
        detail: Optional[str] = None,
    ) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO connection_events (
                    event_type, device_id, session_id, remote_ip, success, detail, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_type,
                    device_id,
                    session_id,
                    remote_ip,
                    1 if success else 0,
                    detail,
                    utc_now_iso(),
                ),
            )

    def list_recent(self, limit: int = 50) -> list[ConnectionEventRecord]:
        rows = self.db.query_all(
            "SELECT * FROM connection_events ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [
            ConnectionEventRecord(
                id=r["id"],
                event_type=r["event_type"],
                device_id=r["device_id"],
                session_id=r["session_id"],
                remote_ip=r["remote_ip"],
                success=bool(r["success"]),
                detail=r["detail"],
                created_at=r["created_at"],
            )
            for r in rows
        ]


@dataclass(frozen=True)
class ApplicationRecord:
    id: str
    adapter_type: str
    display_name: str
    executable_path: Optional[str]
    launch_args: str
    source: str
    publisher: Optional[str]
    version: Optional[str]
    is_approved: bool
    is_available: bool
    last_discovered_at: str
    updated_at: str


@dataclass(frozen=True)
class ApplicationEventRecord:
    id: int
    app_id: Optional[str]
    device_id: Optional[str]
    event_type: str
    success: bool
    detail: Optional[str]
    created_at: str


class ApplicationRepository:
    """Persistence for discovered Windows applications and remote launch permissions."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _row_to_app(row: sqlite3.Row) -> ApplicationRecord:
        return ApplicationRecord(
            id=row["id"],
            adapter_type=row["adapter_type"],
            display_name=row["display_name"],
            executable_path=row["executable_path"],
            launch_args=row["launch_args"] or "[]",
            source=row["source"],
            publisher=row["publisher"],
            version=row["version"],
            is_approved=bool(row["is_approved"]),
            is_available=bool(row["is_available"]),
            last_discovered_at=row["last_discovered_at"],
            updated_at=row["updated_at"],
        )

    def upsert_discovered(
        self,
        app_id: str,
        adapter_type: str,
        display_name: str,
        executable_path: Optional[str],
        launch_args: str,
        source: str,
        publisher: Optional[str],
        version: Optional[str],
        is_available: bool,
    ) -> ApplicationRecord:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT id FROM applications WHERE id = ?",
                (app_id,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO applications (
                        id, adapter_type, display_name, executable_path, launch_args,
                        source, publisher, version, is_approved, is_available,
                        last_discovered_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                    """,
                    (
                        app_id,
                        adapter_type,
                        display_name,
                        executable_path,
                        launch_args,
                        source,
                        publisher,
                        version,
                        1 if is_available else 0,
                        now,
                        now,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE applications
                    SET adapter_type = ?, display_name = ?, executable_path = ?,
                        launch_args = ?, source = ?, publisher = ?, version = ?,
                        is_available = ?, last_discovered_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        adapter_type,
                        display_name,
                        executable_path,
                        launch_args,
                        source,
                        publisher,
                        version,
                        1 if is_available else 0,
                        now,
                        now,
                        app_id,
                    ),
                )
        return self.get_by_id(app_id)  # type: ignore[return-value]

    def get_by_id(self, app_id: str) -> Optional[ApplicationRecord]:
        row = self.db.query_one("SELECT * FROM applications WHERE id = ?", (app_id,))
        return self._row_to_app(row) if row is not None else None

    def list_all(self) -> list[ApplicationRecord]:
        rows = self.db.query_all(
            "SELECT * FROM applications ORDER BY is_approved DESC, display_name COLLATE NOCASE ASC"
        )
        return [self._row_to_app(r) for r in rows]

    def list_approved(self) -> list[ApplicationRecord]:
        rows = self.db.query_all(
            "SELECT * FROM applications WHERE is_approved = 1 ORDER BY display_name COLLATE NOCASE ASC"
        )
        return [self._row_to_app(r) for r in rows]

    def set_approval(self, app_id: str, approved: bool) -> Optional[ApplicationRecord]:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE applications SET is_approved = ?, updated_at = ? WHERE id = ?",
                (1 if approved else 0, now, app_id),
            )
        return self.get_by_id(app_id)

    def mark_missing_unavailable(self, discovered_ids: set[str]) -> None:
        now = utc_now_iso()
        rows = self.db.query_all("SELECT id FROM applications")
        missing = [r["id"] for r in rows if r["id"] not in discovered_ids]
        if not missing:
            return
        with self.db.transaction() as conn:
            for app_id in missing:
                conn.execute(
                    "UPDATE applications SET is_available = 0, updated_at = ? WHERE id = ?",
                    (now, app_id),
                )

    def log_event(
        self,
        event_type: str,
        success: bool,
        app_id: Optional[str] = None,
        device_id: Optional[str] = None,
        detail: Optional[str] = None,
    ) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO application_events (
                    app_id, device_id, event_type, success, detail, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    app_id,
                    device_id,
                    event_type,
                    1 if success else 0,
                    detail,
                    utc_now_iso(),
                ),
            )

    def list_recent_events(self, limit: int = 50) -> list[ApplicationEventRecord]:
        rows = self.db.query_all(
            "SELECT * FROM application_events ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [
            ApplicationEventRecord(
                id=r["id"],
                app_id=r["app_id"],
                device_id=r["device_id"],
                event_type=r["event_type"],
                success=bool(r["success"]),
                detail=r["detail"],
                created_at=r["created_at"],
            )
            for r in rows
        ]
