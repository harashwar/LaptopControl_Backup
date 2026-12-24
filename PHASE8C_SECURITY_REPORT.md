# LaptopControl — Phase 8C Security Report

- **Authentication & Authorization:** All `/api/v1/sync/*` routes enforce `require_authenticated_device` (Ed25519 signature + active session + non-revoked device check). Unauthenticated calls return `401`.
- **Sensitive Data Exclusion:** `LOCAL_ONLY_ENTITIES` (`terminal_directories`, `terminal_sessions`, `terminal_commands`, `terminal_events`, `approved_directories`, `file_transfer_sessions`, `file_operation_events`) are blocked from cloud sync by `SyncPolicyError` (`403 SYNC_POLICY_DENIED`).
- **Secret Management & Redaction:** `MONGODB_URI` is read solely from environment variables (`AgentConfig.from_env()`) and `JsonFormatter` in `agent/logging_setup.py` redacts `mongodb(+srv)://user:pass@` credentials from all log records and tracebacks.
- **CORS & Production Hardening:** `CORSMiddleware` is restricted to `LAPTOPCONTROL_CORS_ORIGINS`; `debug=False` in production; `.gitignore` prevents `.env` or `.db` commits.
- **Conflict Safety:** `revocation_wins` for devices and `closed_session_wins` for sessions prevent stale offline records from re-activating revoked devices or closed sessions.
