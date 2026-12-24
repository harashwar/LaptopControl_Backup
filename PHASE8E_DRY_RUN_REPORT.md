# LaptopControl — Phase 8E Historical Migration Dry-Run Report

**Mode:** Read-Only Dry-Run (`dry_run=True`, zero writes to SQLite or MongoDB Atlas)
**Total SQLite Tables Inspected:** `25` (`20` application tables + `schema_migrations`, `sqlite_sequence`, `sync_outbox`, `sync_checkpoints`, `sync_conflicts`)

## 1. Record Counts & Policy Classification

| Table / Collection | Policy Scope | SQLite Rows | Expected MongoDB Rows |
|---|---|---:|---:|
| `settings` | Syncable | 1 | 1 |
| `devices` | Syncable | 1 | 1 |
| `pairing_requests` | Syncable | 7 | 7 |
| `sessions` | Syncable | 62 | 62 |
| `connection_events` | Syncable | 235 | 235 |
| `applications` | Syncable | 94 | 94 |
| `application_events` | Syncable | 215 | 215 |
| `antigravity_projects` | Syncable | 1 | 1 |
| `antigravity_tasks` | Syncable | 4 | 4 |
| `antigravity_queue` | Syncable | 1 | 1 |
| `antigravity_events` | Syncable | 50 | 50 |
| `media_items` | Syncable | 2 | 2 |
| `media_events` | Syncable | 19 | 19 |
| **Subtotal (Syncable)** | — | **692** | **692** |
| `terminal_directories` | Local-Only Excluded | 1 | 0 (excluded by policy) |
| `terminal_sessions` | Local-Only Excluded | 13 | 0 (excluded by policy) |
| `terminal_commands` | Local-Only Excluded | 24 | 0 (excluded by policy) |
| `terminal_events` | Local-Only Excluded | 137 | 0 (excluded by policy) |
| `approved_directories` | Local-Only Excluded | 1 | 0 (excluded by policy) |
| `file_transfer_sessions` | Local-Only Excluded | 0 | 0 (excluded by policy) |
| `file_operation_events` | Local-Only Excluded | 17 | 0 (excluded by policy) |
| **Subtotal (Local-Only)** | — | **193** | **0** |

## 2. Data Quality & Relationship Validation
- **Missing / Null Primary Keys:** `0`
- **Duplicate Identifiers:** `0`
- **Foreign Key Violations (`PRAGMA foreign_key_check`):** `0`
- **Invalid Records:** `0`
- **Potential Conflicts:** `0` (existing Atlas collections contain only leftover isolated `phase8d_*` test records: `devices=2`, `media_items=2`, `settings=3`; zero historical production records).
