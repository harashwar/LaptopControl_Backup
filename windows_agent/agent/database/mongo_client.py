"""Centralized MongoDB Atlas connection manager, pooling, health checks, and index setup."""

from __future__ import annotations

import os
from typing import Any, Optional

from agent.logging_setup import get_logger

logger = get_logger("database.mongo")


class MongoConfigError(Exception):
    """Raised when MongoDB configuration is missing or invalid."""


class MongoDatabaseManager:
    """Manages pooled PyMongo client lifecycle, indexes, and health checks."""

    def __init__(
        self,
        uri: Optional[str] = None,
        db_name: Optional[str] = None,
        *,
        client: Any = None,
        max_pool_size: int = 20,
        min_pool_size: int = 1,
        server_selection_timeout_ms: int = 5000,
    ) -> None:
        self._uri = (uri if uri is not None else os.environ.get("MONGODB_URI", "")).strip()
        self._db_name = (db_name or os.environ.get("MONGODB_DB_NAME", "laptopcontrol")).strip() or "laptopcontrol"
        self._client = client
        self._max_pool_size = max_pool_size
        self._min_pool_size = min_pool_size
        self._timeout_ms = server_selection_timeout_ms

    @property
    def db_name(self) -> str:
        return self._db_name

    @property
    def is_configured(self) -> bool:
        return bool(self._uri) or self._client is not None

    def connect(self) -> Any:
        if self._client is not None:
            return self._client[self._db_name]
        if not self._uri:
            raise MongoConfigError("MONGODB_URI environment variable is not set")
        from pymongo import MongoClient

        self._client = MongoClient(
            self._uri,
            maxPoolSize=self._max_pool_size,
            minPoolSize=self._min_pool_size,
            serverSelectionTimeoutMS=self._timeout_ms,
            retryWrites=True,
        )
        return self._client[self._db_name]

    @property
    def db(self) -> Any:
        return self.connect()

    def ping(self) -> bool:
        """Verify MongoDB Atlas connectivity without exposing credentials."""
        try:
            self.db.command("ping")
            return True
        except Exception as exc:
            logger.warning("MongoDB ping failed", extra={"extra_data": {"error": type(exc).__name__}})
            return False

    def ensure_indexes(self) -> dict[str, list[str]]:
        """Create required unique and query indexes across all LaptopControl collections."""
        database = self.db
        created: dict[str, list[str]] = {}

        specs: dict[str, list[tuple[list[tuple[str, int]], dict[str, Any]]]] = {
            "settings": [([("key", 1)], {"unique": True})],
            "devices": [
                ([("id", 1)], {"unique": True}),
                ([("key_fingerprint", 1)], {"unique": True}),
                ([("status", 1)], {}),
            ],
            "pairing_requests": [
                ([("id", 1)], {"unique": True}),
                ([("status", 1), ("expires_at", 1)], {}),
            ],
            "sessions": [
                ([("id", 1)], {"unique": True}),
                ([("device_id", 1), ("status", 1)], {}),
            ],
            "connection_events": [
                ([("sqlite_id", 1)], {"unique": True, "sparse": True}),
                ([("created_at", -1)], {}),
            ],
            "applications": [
                ([("id", 1)], {"unique": True}),
                ([("is_approved", 1), ("display_name", 1)], {}),
            ],
            "application_events": [
                ([("sqlite_id", 1)], {"unique": True, "sparse": True}),
                ([("created_at", -1)], {}),
            ],
            "terminal_directories": [
                ([("id", 1)], {"unique": True}),
                ([("path", 1)], {"unique": True}),
                ([("is_active", 1)], {}),
            ],
            "terminal_sessions": [
                ([("id", 1)], {"unique": True}),
                ([("device_id", 1), ("status", 1)], {}),
            ],
            "terminal_commands": [
                ([("id", 1)], {"unique": True}),
                ([("session_id", 1), ("created_at", -1)], {}),
            ],
            "terminal_events": [
                ([("sqlite_id", 1)], {"unique": True, "sparse": True}),
                ([("created_at", -1)], {}),
            ],
            "antigravity_projects": [
                ([("id", 1)], {"unique": True}),
                ([("path", 1)], {"unique": True}),
                ([("is_active", 1)], {}),
            ],
            "antigravity_tasks": [
                ([("id", 1)], {"unique": True}),
                ([("status", 1), ("queue_position", 1)], {}),
            ],
            "antigravity_queue": [([("id", 1)], {"unique": True})],
            "antigravity_events": [
                ([("sqlite_id", 1)], {"unique": True, "sparse": True}),
                ([("created_at", -1)], {}),
            ],
            "media_items": [
                ([("id", 1)], {"unique": True}),
                ([("filename", 1)], {"unique": True}),
                ([("status", 1)], {}),
                ([("media_type", 1), ("created_at", -1)], {}),
            ],
            "media_events": [
                ([("sqlite_id", 1)], {"unique": True, "sparse": True}),
                ([("timestamp", -1)], {}),
            ],
            "approved_directories": [
                ([("dir_id", 1)], {"unique": True}),
                ([("root_path", 1)], {"unique": True}),
            ],
            "file_transfer_sessions": [
                ([("transfer_id", 1)], {"unique": True}),
                ([("status", 1), ("updated_at", -1)], {}),
            ],
            "file_operation_events": [
                ([("sqlite_id", 1)], {"unique": True, "sparse": True}),
                ([("timestamp", -1)], {}),
            ],
        }

        for col_name, index_list in specs.items():
            col = database[col_name]
            names: list[str] = []
            for keys, kwargs in index_list:
                names.append(col.create_index(keys, **kwargs))
            created[col_name] = names

        return created

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None
