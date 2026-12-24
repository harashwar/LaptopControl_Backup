# LaptopControl — Phase 4 Security Report

**Date:** 2026-12-24  
**Project Root:** `C:\Users\haras\Desktop\AI_agent\app_control\LaptopControl`

---

## 1. Security Controls Implemented

1. **Authentication & Authorization:**
   - Every `/api/v1/terminal/*` endpoint enforces Ed25519 request signatures (`X-Device-Id`, `X-Session-Id`, `X-Timestamp`, `X-Signature`), active session checks, and device revocation checks.
   - `/ws/v1/terminal` requires a signed `terminal.auth` frame with a 60-second timestamp window before subscribing to session output.
   - Approve/reject actions exist exclusively in the Windows PySide6 agent UI and cannot be invoked remotely from Android.
2. **Working Directory Enforcement:**
   - Android can only select directories explicitly added on Windows (`terminal_directories`).
   - Canonical path validation (`os.path.realpath` + `os.path.commonpath`), literal `..` rejection, and symlink/Windows junction (`FILE_ATTRIBUTE_REPARSE_POINT`) escape detection run before session creation, `cd`, and every command.
3. **Process Execution & Resource Limits:**
   - Commands execute via `asyncio.create_subprocess_exec(..., shell=False)` using `powershell.exe -NoProfile -NonInteractive -Command` with `CREATE_NO_WINDOW` and `CREATE_NEW_PROCESS_GROUP`.
   - No automatic administrator elevation or hidden persistence.
   - Limits: 5 active sessions/device, 3 concurrent running commands, 256 KB output cap per command, 5–300 s command timeout, and `taskkill /T /F` process-tree cleanup on stop/timeout/disconnect.
   - Idempotency via unique `(device_id, client_request_id)` prevents duplicate command execution.
4. **High-Risk & Pre-Delete Safeguards:**
   - Only `format`, `diskpart`, `bcdedit`, `shutdown`, `restart`, `Restart-Computer`, and `Stop-Computer` require explicit Windows confirmation. Normal commands execute without individual Windows confirmation inside approved working directories.
   - Delete commands (`rm`, `del`, `erase`, `rmdir`, `rd`, `Remove-Item`, `ri`) automatically log `terminal.delete_attempt` and back up existing targeted files/folders (up to 50 MB total per command) to `%LOCALAPPDATA%\LaptopControl\deleted_backups\` before deletion (`terminal.file_backed_up`).
5. **Audit Logging:**
   - Lifecycle events (`terminal.directory_added`, `terminal.session_created`, `terminal.command_requested`, `terminal.command_approved`, `terminal.command_rejected`, `terminal.command_started`, `terminal.command_completed`, `terminal.command_failed`, `terminal.delete_attempt`, `terminal.file_backed_up`, `terminal.device_stopped`, `terminal.stopped_all`) are recorded in `terminal_events`.
   - Passwords, tokens, and secrets are not logged in `terminal_events`.

---

## 2. Known Limitations & Network Boundary

- **Trusted LAN Only:** Traffic uses cleartext HTTP/WebSocket on the local Wi-Fi network. It is **not** suitable for public internet exposure. TLS with certificate pinning/validation remains a required future security phase.
- **No Internet Relay / Port Forwarding:** Out of scope for Phase 4.
- **Shutdown Ordering Note:** A minor `sqlite3.ProgrammingError: Cannot operate on a closed database` was observed in uvicorn logs on shutdown when the GUI closed the DB connection while a WS session was finishing `close()`; it does not affect runtime or DB integrity (`PRAGMA integrity_check` returned `ok`).
- **Delete Backup Size Cap:** Files/folders exceeding 50 MB total in a single delete command are logged as `terminal.delete_attempt` but skipped by the automatic copy backup to prevent exhausting disk space.
