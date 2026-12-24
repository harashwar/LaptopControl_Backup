"""MongoDB repository implementations matching the SQLite repository interfaces."""

from __future__ import annotations

import uuid
from typing import Any, Optional

from agent.database.repositories import (
    ConnectionEventRecord,
    DeviceRecord,
    PairingRequestRecord,
    SessionRecord,
    utc_now_iso,
)


class MongoSettingsRepository:
    def __init__(self, db: Any) -> None:
        self._col = db["settings"]

    def get(self, key: str, default: Optional[str] = None) -> Optional[str]:
        doc = self._col.find_one({"key": key})
        return str(doc["value"]) if doc and "value" in doc else default

    def set(self, key: str, value: str) -> None:
        self._col.update_one(
            {"key": key},
            {"$set": {"key": key, "value": value, "updated_at": utc_now_iso()}},
            upsert=True,
        )

    def get_or_create_agent_id(self) -> str:
        existing = self.get("agent_id")
        if existing:
            return existing
        new_id = str(uuid.uuid4())
        self.set("agent_id", new_id)
        return new_id


class MongoDeviceRepository:
    def __init__(self, db: Any) -> None:
        self._col = db["devices"]

    @staticmethod
    def _doc_to_record(doc: dict[str, Any]) -> DeviceRecord:
        return DeviceRecord(
            id=doc["id"],
            device_name=doc["device_name"],
            device_model=doc.get("device_model"),
            public_key=doc["public_key"],
            key_fingerprint=doc["key_fingerprint"],
            credential_ref=doc["credential_ref"],
            status=doc["status"],
            paired_at=doc["paired_at"],
            last_seen_at=doc.get("last_seen_at"),
            revoked_at=doc.get("revoked_at"),
        )

    def get_by_id(self, device_id: str) -> Optional[DeviceRecord]:
        doc = self._col.find_one({"id": device_id})
        return self._doc_to_record(doc) if doc else None

    def get_by_fingerprint(self, fingerprint: str) -> Optional[DeviceRecord]:
        doc = self._col.find_one({"key_fingerprint": fingerprint})
        return self._doc_to_record(doc) if doc else None

    def list_all(self) -> list[DeviceRecord]:
        docs = self._col.find({}).sort("paired_at", -1)
        return [self._doc_to_record(d) for d in docs]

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
        if existing is not None:
            self._col.update_one(
                {"id": existing.id},
                {
                    "$set": {
                        "device_name": device_name,
                        "device_model": device_model,
                        "public_key": public_key,
                        "credential_ref": credential_ref,
                        "status": "active",
                        "last_seen_at": now,
                        "revoked_at": None,
                    }
                },
            )
            return self.get_by_id(existing.id)  # type: ignore[return-value]

        device_id = str(uuid.uuid4())
        self._col.insert_one(
            {
                "id": device_id,
                "device_name": device_name,
                "device_model": device_model,
                "public_key": public_key,
                "key_fingerprint": key_fingerprint,
                "credential_ref": credential_ref,
                "status": "active",
                "paired_at": now,
                "last_seen_at": now,
                "revoked_at": None,
            }
        )
        return self.get_by_id(device_id)  # type: ignore[return-value]

    def touch_last_seen(self, device_id: str) -> None:
        self._col.update_one({"id": device_id}, {"$set": {"last_seen_at": utc_now_iso()}})

    def revoke(self, device_id: str) -> Optional[DeviceRecord]:
        now = utc_now_iso()
        self._col.update_one(
            {"id": device_id},
            {"$set": {"status": "revoked", "revoked_at": now}},
        )
        return self.get_by_id(device_id)


class MongoPairingRepository:
    def __init__(self, db: Any) -> None:
        self._col = db["pairing_requests"]

    @staticmethod
    def _doc_to_record(doc: dict[str, Any]) -> PairingRequestRecord:
        return PairingRequestRecord(
            id=doc["id"],
            challenge_hash=doc["challenge_hash"],
            status=doc["status"],
            device_name=doc.get("device_name"),
            device_model=doc.get("device_model"),
            pending_public_key=doc.get("pending_public_key"),
            device_id=doc.get("device_id"),
            created_at=doc["created_at"],
            expires_at=doc["expires_at"],
            resolved_at=doc.get("resolved_at"),
        )

    def create_challenge(self, pairing_id: str, challenge_hash: str, expires_at: str) -> PairingRequestRecord:
        now = utc_now_iso()
        self._col.insert_one(
            {
                "id": pairing_id,
                "challenge_hash": challenge_hash,
                "status": "created",
                "device_name": None,
                "device_model": None,
                "pending_public_key": None,
                "device_id": None,
                "created_at": now,
                "expires_at": expires_at,
                "resolved_at": None,
            }
        )
        return self.get(pairing_id)  # type: ignore[return-value]

    def get(self, pairing_id: str) -> Optional[PairingRequestRecord]:
        doc = self._col.find_one({"id": pairing_id})
        return self._doc_to_record(doc) if doc else None

    def mark_awaiting_approval(
        self,
        pairing_id: str,
        device_name: str,
        device_model: Optional[str],
        pending_public_key: str,
    ) -> Optional[PairingRequestRecord]:
        self._col.update_one(
            {"id": pairing_id},
            {
                "$set": {
                    "status": "awaiting_approval",
                    "device_name": device_name,
                    "device_model": device_model,
                    "pending_public_key": pending_public_key,
                }
            },
        )
        return self.get(pairing_id)

    def resolve(self, pairing_id: str, status: str, device_id: Optional[str] = None) -> Optional[PairingRequestRecord]:
        self._col.update_one(
            {"id": pairing_id},
            {
                "$set": {
                    "status": status,
                    "device_id": device_id,
                    "resolved_at": utc_now_iso(),
                }
            },
        )
        return self.get(pairing_id)

    def list_awaiting_approval(self) -> list[PairingRequestRecord]:
        docs = self._col.find({"status": "awaiting_approval"}).sort("created_at", 1)
        return [self._doc_to_record(d) for d in docs]


class MongoSessionRepository:
    def __init__(self, db: Any) -> None:
        self._col = db["sessions"]

    @staticmethod
    def _doc_to_record(doc: dict[str, Any]) -> SessionRecord:
        return SessionRecord(
            id=doc["id"],
            device_id=doc["device_id"],
            remote_ip=doc.get("remote_ip"),
            status=doc["status"],
            created_at=doc["created_at"],
            last_activity_at=doc["last_activity_at"],
            closed_at=doc.get("closed_at"),
        )

    def create(self, device_id: str, remote_ip: Optional[str]) -> SessionRecord:
        now = utc_now_iso()
        session_id = str(uuid.uuid4())
        self._col.insert_one(
            {
                "id": session_id,
                "device_id": device_id,
                "remote_ip": remote_ip,
                "status": "active",
                "created_at": now,
                "last_activity_at": now,
                "closed_at": None,
            }
        )
        return self.get_by_id(session_id)  # type: ignore[return-value]

    def get_by_id(self, session_id: str) -> Optional[SessionRecord]:
        doc = self._col.find_one({"id": session_id})
        return self._doc_to_record(doc) if doc else None

    def touch(self, session_id: str) -> None:
        self._col.update_one({"id": session_id}, {"$set": {"last_activity_at": utc_now_iso()}})

    def close(self, session_id: str) -> None:
        self._col.update_one(
            {"id": session_id},
            {"$set": {"status": "closed", "closed_at": utc_now_iso()}},
        )

    def close_for_device(self, device_id: str) -> None:
        self._col.update_many(
            {"device_id": device_id, "status": "active"},
            {"$set": {"status": "closed", "closed_at": utc_now_iso()}},
        )


class MongoConnectionEventRepository:
    def __init__(self, db: Any) -> None:
        self._col = db["connection_events"]

    def log(
        self,
        event_type: str,
        success: bool,
        *,
        device_id: Optional[str] = None,
        session_id: Optional[str] = None,
        remote_ip: Optional[str] = None,
        detail: Optional[str] = None,
    ) -> None:
        self._col.insert_one(
            {
                "event_type": event_type,
                "device_id": device_id,
                "session_id": session_id,
                "remote_ip": remote_ip,
                "success": bool(success),
                "detail": detail,
                "created_at": utc_now_iso(),
            }
        )

    def list_recent(self, limit: int = 50) -> list[ConnectionEventRecord]:
        docs = self._col.find({}).sort("created_at", -1).limit(max(1, min(limit, 200)))
        result: list[ConnectionEventRecord] = []
        for idx, d in enumerate(docs, start=1):
            result.append(
                ConnectionEventRecord(
                    id=int(d.get("sqlite_id") or idx),
                    event_type=d["event_type"],
                    device_id=d.get("device_id"),
                    session_id=d.get("session_id"),
                    remote_ip=d.get("remote_ip"),
                    success=bool(d.get("success", False)),
                    detail=d.get("detail"),
                    created_at=d["created_at"],
                )
            )
        return result
