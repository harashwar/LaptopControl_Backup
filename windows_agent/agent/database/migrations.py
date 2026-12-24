"""SQLite schema migrations for LaptopControl Windows agent."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS devices (
            id TEXT PRIMARY KEY,
            device_name TEXT NOT NULL,
            device_model TEXT,
            public_key TEXT NOT NULL,
            key_fingerprint TEXT NOT NULL UNIQUE,
            credential_ref TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active', 'revoked')),
            paired_at TEXT NOT NULL,
            last_seen_at TEXT,
            revoked_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_devices_status ON devices(status);

        CREATE TABLE IF NOT EXISTS pairing_requests (
            id TEXT PRIMARY KEY,
            challenge_hash TEXT NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN ('pending', 'awaiting_confirmation', 'approved', 'rejected', 'expired')
            ),
            device_name TEXT,
            device_model TEXT,
            pending_public_key TEXT,
            device_id TEXT REFERENCES devices(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            resolved_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_pairing_status ON pairing_requests(status);

        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            remote_ip TEXT,
            status TEXT NOT NULL CHECK (
                status IN ('active', 'closed', 'revoked', 'disconnected')
            ),
            created_at TEXT NOT NULL,
            last_activity_at TEXT NOT NULL,
            closed_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_sessions_device_status ON sessions(device_id, status);

        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS connection_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            device_id TEXT REFERENCES devices(id) ON DELETE SET NULL,
            session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
            remote_ip TEXT,
            success INTEGER NOT NULL CHECK (success IN (0, 1)),
            detail TEXT,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_events_created_at ON connection_events(created_at DESC);
        """,
    ),
    (
        2,
        """
        CREATE TABLE IF NOT EXISTS applications (
            id TEXT PRIMARY KEY,
            adapter_type TEXT NOT NULL DEFAULT 'generic_windows',
            display_name TEXT NOT NULL,
            executable_path TEXT,
            launch_args TEXT NOT NULL DEFAULT '[]',
            source TEXT NOT NULL,
            publisher TEXT,
            version TEXT,
            is_approved INTEGER NOT NULL DEFAULT 0 CHECK (is_approved IN (0, 1)),
            is_available INTEGER NOT NULL DEFAULT 1 CHECK (is_available IN (0, 1)),
            last_discovered_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_applications_approved ON applications(is_approved);

        CREATE TABLE IF NOT EXISTS application_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            app_id TEXT REFERENCES applications(id) ON DELETE SET NULL,
            device_id TEXT REFERENCES devices(id) ON DELETE SET NULL,
            event_type TEXT NOT NULL,
            success INTEGER NOT NULL CHECK (success IN (0, 1)),
            detail TEXT,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_app_events_created_at ON application_events(created_at DESC);
        """,
    ),
    (
        3,
        """
        CREATE TABLE IF NOT EXISTS terminal_directories (
            id TEXT PRIMARY KEY,
            path TEXT NOT NULL UNIQUE,
            label TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_terminal_dirs_active ON terminal_directories(is_active);

        CREATE TABLE IF NOT EXISTS terminal_sessions (
            id TEXT PRIMARY KEY,
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            directory_id TEXT REFERENCES terminal_directories(id) ON DELETE SET NULL,
            working_dir TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active', 'closed', 'disconnected')),
            running_command_id TEXT,
            created_at TEXT NOT NULL,
            last_activity_at TEXT NOT NULL,
            closed_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_terminal_sessions_device_status ON terminal_sessions(device_id, status);

        CREATE TABLE IF NOT EXISTS terminal_commands (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL REFERENCES terminal_sessions(id) ON DELETE CASCADE,
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            client_request_id TEXT NOT NULL,
            command_text TEXT NOT NULL,
            working_dir TEXT NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN (
                    'pending_approval',
                    'approved',
                    'rejected',
                    'running',
                    'completed',
                    'failed',
                    'stopped',
                    'timeout'
                )
            ),
            is_high_risk INTEGER NOT NULL DEFAULT 0 CHECK (is_high_risk IN (0, 1)),
            risk_reason TEXT,
            exit_code INTEGER,
            output_truncated INTEGER NOT NULL DEFAULT 0 CHECK (output_truncated IN (0, 1)),
            created_at TEXT NOT NULL,
            approved_at TEXT,
            started_at TEXT,
            finished_at TEXT,
            UNIQUE (device_id, client_request_id)
        );

        CREATE INDEX IF NOT EXISTS idx_terminal_commands_session ON terminal_commands(session_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS terminal_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT REFERENCES terminal_sessions(id) ON DELETE SET NULL,
            command_id TEXT REFERENCES terminal_commands(id) ON DELETE SET NULL,
            device_id TEXT REFERENCES devices(id) ON DELETE SET NULL,
            event_type TEXT NOT NULL,
            success INTEGER NOT NULL CHECK (success IN (0, 1)),
            detail TEXT,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_terminal_events_created_at ON terminal_events(created_at DESC);
        """,
    ),
    (
        4,
        """
        CREATE TABLE IF NOT EXISTS antigravity_projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            path TEXT NOT NULL UNIQUE,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_ag_projects_active ON antigravity_projects(is_active);

        CREATE TABLE IF NOT EXISTS antigravity_tasks (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES antigravity_projects(id) ON DELETE CASCADE,
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            client_request_id TEXT NOT NULL,
            prompt_text TEXT NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN (
                    'queued',
                    'waiting_for_approval',
                    'submitting',
                    'running',
                    'completed',
                    'failed',
                    'needs_attention',
                    'cancelled',
                    'paused'
                )
            ),
            queue_position INTEGER NOT NULL,
            result_summary TEXT,
            error_message TEXT,
            confidence_score REAL NOT NULL DEFAULT 0.0,
            created_at TEXT NOT NULL,
            approved_at TEXT,
            submitted_at TEXT,
            completed_at TEXT,
            UNIQUE (device_id, client_request_id)
        );

        CREATE INDEX IF NOT EXISTS idx_ag_tasks_status_pos ON antigravity_tasks(status, queue_position ASC);

        CREATE TABLE IF NOT EXISTS antigravity_queue (
            id TEXT PRIMARY KEY,
            state TEXT NOT NULL CHECK (state IN ('running', 'paused')),
            current_task_id TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS antigravity_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id TEXT REFERENCES antigravity_tasks(id) ON DELETE SET NULL,
            project_id TEXT REFERENCES antigravity_projects(id) ON DELETE SET NULL,
            device_id TEXT REFERENCES devices(id) ON DELETE SET NULL,
            event_type TEXT NOT NULL,
            success INTEGER NOT NULL CHECK (success IN (0, 1)),
            detail TEXT,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_ag_events_created_at ON antigravity_events(created_at DESC);
        """,
    ),
    (
        5,
        """
        CREATE TABLE IF NOT EXISTS media_items (
            id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            media_type TEXT NOT NULL CHECK (media_type IN ('screenshot', 'recording')),
            relative_path TEXT NOT NULL UNIQUE,
            mime_type TEXT NOT NULL,
            file_size INTEGER NOT NULL DEFAULT 0,
            width INTEGER NOT NULL DEFAULT 0,
            height INTEGER NOT NULL DEFAULT 0,
            duration_seconds REAL NOT NULL DEFAULT 0.0,
            sha256 TEXT NOT NULL DEFAULT '',
            monitor_info TEXT,
            created_at TEXT NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN ('capturing', 'recording', 'finalizing', 'ready', 'failed', 'deleted')
            )
        );

        CREATE INDEX IF NOT EXISTS idx_media_items_type_created ON media_items(media_type, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_media_items_status ON media_items(status);

        CREATE TABLE IF NOT EXISTS media_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            media_id TEXT REFERENCES media_items(id) ON DELETE SET NULL,
            device_id TEXT REFERENCES devices(id) ON DELETE SET NULL,
            timestamp TEXT NOT NULL,
            details_json TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_media_events_ts ON media_events(timestamp DESC);
        """,
    ),
    (
        6,
        """
        CREATE TABLE IF NOT EXISTS approved_directories (
            dir_id TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            root_path TEXT NOT NULL UNIQUE,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS file_transfer_sessions (
            transfer_id TEXT PRIMARY KEY,
            device_id TEXT NOT NULL,
            direction TEXT NOT NULL,
            root_id TEXT NOT NULL,
            rel_path TEXT NOT NULL,
            file_name TEXT NOT NULL,
            total_bytes INTEGER NOT NULL DEFAULT 0,
            transferred_bytes INTEGER NOT NULL DEFAULT 0,
            sha256 TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            error_message TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT NOT NULL DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_file_transfers_status
            ON file_transfer_sessions(status, updated_at DESC);

        CREATE TABLE IF NOT EXISTS file_operation_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id TEXT NOT NULL,
            operation TEXT NOT NULL,
            root_id TEXT NOT NULL DEFAULT '',
            target_path TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            timestamp TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_file_events_ts
            ON file_operation_events(timestamp DESC);
        """,
    ),
    (
        7,
        """
        CREATE TABLE IF NOT EXISTS sync_outbox (
            outbox_id TEXT PRIMARY KEY,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            sync_id TEXT NOT NULL UNIQUE,
            operation TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'pending',
            retry_count INTEGER NOT NULL DEFAULT 0,
            next_retry_at TEXT NOT NULL,
            last_error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            synced_at TEXT NOT NULL DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_sync_outbox_status_retry
            ON sync_outbox(status, next_retry_at ASC);

        CREATE TABLE IF NOT EXISTS sync_checkpoints (
            entity_type TEXT PRIMARY KEY,
            last_pulled_at TEXT NOT NULL DEFAULT '',
            last_pushed_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sync_conflicts (
            conflict_id TEXT PRIMARY KEY,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            local_version INTEGER NOT NULL,
            cloud_version INTEGER NOT NULL,
            resolution_policy TEXT NOT NULL,
            winner TEXT NOT NULL,
            details_json TEXT NOT NULL DEFAULT '{}',
            resolved INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
        """,
    ),
]


def apply_migrations(conn: sqlite3.Connection) -> None:
    """Apply all pending SQLite schema migrations inside transactions."""
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        );
        """
    )
    applied = {
        row[0]
        for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    now = datetime.now(timezone.utc).isoformat()
    for version, sql in MIGRATIONS:
        if version in applied:
            continue
        with conn:
            conn.executescript(sql)
            conn.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (version, now),
            )
