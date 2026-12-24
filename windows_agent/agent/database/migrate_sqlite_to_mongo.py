"""Safe, idempotent SQLite-to-MongoDB Atlas migration and verification tool.

SQLite is opened strictly read-only (?mode=ro) and is never modified or deleted.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent.config import default_data_dir
from agent.database.mongo_client import MongoDatabaseManager
from agent.sync.sync_policies import LOCAL_ONLY_ENTITIES

# Mapping of SQLite table -> natural unique key column(s) in MongoDB
TABLE_KEY_MAP: dict[str, tuple[str, ...]] = {
    "settings": ("key",),
    "devices": ("id",),
    "pairing_requests": ("id",),
    "sessions": ("id",),
    "connection_events": ("sqlite_id",),
    "applications": ("id",),
    "application_events": ("sqlite_id",),
    "terminal_directories": ("id",),
    "terminal_sessions": ("id",),
    "terminal_commands": ("id",),
    "terminal_events": ("sqlite_id",),
    "antigravity_projects": ("id",),
    "antigravity_tasks": ("id",),
    "antigravity_queue": ("id",),
    "antigravity_events": ("sqlite_id",),
    "media_items": ("id",),
    "media_events": ("sqlite_id",),
    "approved_directories": ("dir_id",),
    "file_transfer_sessions": ("transfer_id",),
    "file_operation_events": ("sqlite_id",),
}

BOOL_COLUMNS = frozenset({"success", "is_approved", "is_available", "is_active", "is_high_risk", "output_truncated", "enabled"})


@dataclass
class TableMigrationStats:
    table: str
    sqlite_rows: int
    mongo_rows_after: int
    upserted: int
    matched_existing: int
    failed: int


def _row_to_mongo_doc(table: str, row: sqlite3.Row) -> tuple[dict[str, Any], dict[str, Any]]:
    doc: dict[str, Any] = {}
    for col in row.keys():
        val = row[col]
        if col in BOOL_COLUMNS and val is not None:
            val = bool(val)
        if col == "id" and TABLE_KEY_MAP[table] == ("sqlite_id",):
            doc["sqlite_id"] = int(val)
        else:
            doc[col] = val

    key_fields = TABLE_KEY_MAP[table]
    filt = {k: doc[k] for k in key_fields}
    return filt, doc


def migrate_sqlite_to_mongo(
    sqlite_path: Path,
    mongo_manager: MongoDatabaseManager,
    *,
    dry_run: bool = False,
    include_sensitive: bool = False,
) -> list[TableMigrationStats]:
    """Read SQLite in strict read-only mode and idempotently upsert into MongoDB."""
    if not sqlite_path.exists():
        raise FileNotFoundError(f"SQLite database not found: {sqlite_path}")

    uri = f"file:{sqlite_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    stats: list[TableMigrationStats] = []
    try:
        db = None if dry_run else mongo_manager.db
        if not dry_run:
            mongo_manager.ensure_indexes()

        for table in TABLE_KEY_MAP:
            if not include_sensitive and table in LOCAL_ONLY_ENTITIES:
                continue
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            if not exists:
                stats.append(TableMigrationStats(table, 0, 0, 0, 0, 0))
                continue

            rows = conn.execute(f'SELECT * FROM "{table}"').fetchall()
            sqlite_count = len(rows)

            if dry_run:
                stats.append(TableMigrationStats(table, sqlite_count, 0, 0, 0, 0))
                continue

            col = db[table]
            upserted = 0
            matched = 0
            failed = 0
            for row in rows:
                try:
                    filt, doc = _row_to_mongo_doc(table, row)
                    res = col.update_one(filt, {"$setOnInsert": doc}, upsert=True)
                    if res.upserted_id is not None:
                        upserted += 1
                    else:
                        matched += 1
                except Exception:
                    failed += 1

            mongo_after = int(col.count_documents({}))
            stats.append(
                TableMigrationStats(
                    table=table,
                    sqlite_rows=sqlite_count,
                    mongo_rows_after=mongo_after,
                    upserted=upserted,
                    matched_existing=matched,
                    failed=failed,
                )
            )
    finally:
        conn.close()

    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate LaptopControl SQLite DB to MongoDB Atlas")
    parser.add_argument(
        "--sqlite-path",
        type=Path,
        default=default_data_dir() / "laptopcontrol.db",
        help="Path to existing SQLite database (opened read-only)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Inspect SQLite counts without writing to MongoDB")
    parser.add_argument("--include-sensitive", action="store_true", help="Include local-only terminal/file-manager tables")
    args = parser.parse_args()

    from agent.config import AgentConfig
    cfg = AgentConfig.from_env()
    mgr = MongoDatabaseManager(uri=cfg.mongodb_uri, db_name=cfg.mongodb_db_name, server_selection_timeout_ms=15000)
    if not args.dry_run and not mgr.is_configured:
        print("ERROR: MONGODB_URI environment variable is not set. Aborting live migration.")
        return 2

    try:
        results = migrate_sqlite_to_mongo(
            args.sqlite_path,
            mgr,
            dry_run=args.dry_run,
            include_sensitive=args.include_sensitive,
        )
        total_sql = sum(r.sqlite_rows for r in results)
        total_failed = sum(r.failed for r in results)
        print(f"Tables: {len(results)}, SQLite total rows: {total_sql}, Failed: {total_failed}")
        for r in results:
            print(f"  {r.table}: sqlite={r.sqlite_rows} mongo={r.mongo_rows_after} upserted={r.upserted} existing={r.matched_existing} failed={r.failed}")
        return 0 if total_failed == 0 else 1
    finally:
        mgr.close()


if __name__ == "__main__":
    raise SystemExit(main())
