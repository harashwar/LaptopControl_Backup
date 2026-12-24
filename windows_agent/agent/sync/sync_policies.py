"""Synchronization entity policies and deterministic conflict resolution."""

from __future__ import annotations

from typing import Any

SYNCABLE_ENTITIES = frozenset(
    {
        "settings",
        "devices",
        "pairing_requests",
        "sessions",
        "connection_events",
        "applications",
        "application_events",
        "antigravity_projects",
        "antigravity_tasks",
        "antigravity_queue",
        "antigravity_events",
        "media_items",
        "media_events",
    }
)

# Sensitive local-only tables excluded from automatic cloud sync unless explicitly authorized
LOCAL_ONLY_ENTITIES = frozenset(
    {
        "terminal_directories",
        "terminal_sessions",
        "terminal_commands",
        "terminal_events",
        "approved_directories",
        "file_transfer_sessions",
        "file_operation_events",
    }
)

APPEND_ONLY_ENTITIES = frozenset(
    {
        "connection_events",
        "application_events",
        "antigravity_events",
        "media_events",
    }
)


class SyncPolicyError(Exception):
    """Raised when an operation violates synchronization security or entity policy."""


def validate_sync_entity(entity_type: str, *, allow_sensitive: bool = False) -> str:
    clean = entity_type.strip()
    if clean in LOCAL_ONLY_ENTITIES and not allow_sensitive:
        raise SyncPolicyError(f"Entity '{clean}' is restricted to local storage by security policy")
    if clean not in SYNCABLE_ENTITIES and not (allow_sensitive and clean in LOCAL_ONLY_ENTITIES):
        raise SyncPolicyError(f"Unsupported sync entity '{clean}'")
    return clean


def resolve_conflict(
    entity_type: str,
    local_doc: dict[str, Any],
    cloud_doc: dict[str, Any],
) -> tuple[str, str, dict[str, Any]]:
    """Resolve conflict between local and cloud versions.

    Returns (winner: 'local' | 'cloud', policy_name: str, winning_doc: dict).
    Never silently discards; caller logs resolution to sync_conflicts.
    """
    # Tombstone deletion wins for mutable entities
    local_del = local_doc.get("deleted_at")
    cloud_del = cloud_doc.get("deleted_at")
    if local_del and not cloud_del:
        return "local", "tombstone_wins", local_doc
    if cloud_del and not local_del:
        return "cloud", "tombstone_wins", cloud_doc

    if entity_type == "devices":
        if cloud_doc.get("status") == "revoked" and local_doc.get("status") != "revoked":
            return "cloud", "revocation_wins", cloud_doc
        if local_doc.get("status") == "revoked" and cloud_doc.get("status") != "revoked":
            return "local", "revocation_wins", local_doc

    if entity_type == "sessions":
        if cloud_doc.get("status") == "closed" and local_doc.get("status") != "closed":
            return "cloud", "closed_session_wins", cloud_doc
        if local_doc.get("status") == "closed" and cloud_doc.get("status") != "closed":
            return "local", "closed_session_wins", local_doc

    if entity_type == "pairing_requests":
        terminal = {"approved", "rejected", "expired"}
        c_term = cloud_doc.get("status") in terminal
        l_term = local_doc.get("status") in terminal
        if c_term and not l_term:
            return "cloud", "terminal_pairing_wins", cloud_doc
        if l_term and not c_term:
            return "local", "terminal_pairing_wins", local_doc

    if entity_type == "antigravity_tasks":
        rank = {
            "queued": 1,
            "waiting_for_approval": 2,
            "submitting": 3,
            "running": 4,
            "needs_attention": 5,
            "completed": 6,
            "failed": 6,
            "cancelled": 6,
        }
        l_rank = rank.get(str(local_doc.get("status", "")), 0)
        c_rank = rank.get(str(cloud_doc.get("status", "")), 0)
        if l_rank != c_rank:
            return ("local", "task_progress_wins", local_doc) if l_rank > c_rank else ("cloud", "task_progress_wins", cloud_doc)

    # Default: higher version wins; tie-break by newer updated_at
    l_ver = int(local_doc.get("version") or 1)
    c_ver = int(cloud_doc.get("version") or 1)
    if l_ver != c_ver:
        return ("local", "higher_version_wins", local_doc) if l_ver > c_ver else ("cloud", "higher_version_wins", cloud_doc)

    l_ts = str(local_doc.get("updated_at") or "")
    c_ts = str(cloud_doc.get("updated_at") or "")
    if c_ts > l_ts:
        return "cloud", "newer_timestamp_wins", cloud_doc
    return "local", "newer_timestamp_wins", local_doc
