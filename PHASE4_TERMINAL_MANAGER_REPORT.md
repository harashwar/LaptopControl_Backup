# LaptopControl — Phase 4: Terminal Manager & Restricted Task Execution Report

**Date:** 2026-12-24  
**Project Root:** `C:\Users\haras\Desktop\AI_agent\app_control\LaptopControl`  
**Android Device:** `23076RN4BI` (Android 15, API 35, ADB serial `b281c8f72cf2`)  
**Decision:** **PASS**

---

## 1. Summary

Phase 4 adds a Windows-supervised **Terminal Manager** accessible from the paired Android application over the trusted LAN, while preserving all Phase 1–3C functionality (device pairing, Ed25519 authentication, Application Manager, live 1080p screen streaming, remote mouse/touchpad, and remote keyboard).

Key capabilities delivered:
- Approved working-directory management on Windows (Add/Remove directories; canonical path validation and symlink/junction escape rejection).
- Terminal session lifecycle (Create, List, Select, `cd` within approved roots, Close, stale crash recovery).
- Command approval policy: Windows confirmation is required only for `format`, `diskpart`, `bcdedit`, `shutdown`, `restart`, `Restart-Computer`, and `Stop-Computer`; normal commands (including multiline PowerShell scripts, pipes, and `rm`) execute without individual Windows confirmation.
- Automatic inactive session cleanup: previously idle sessions close immediately when creating a new session, and any active idle session auto-closes after 5 minutes of inactivity.
- Android Copy button in `TerminalOutputPanel` to copy stdout/stderr to the clipboard.
- Automatic pre-delete backup & audit logging: delete commands (`rm`, `del`, `erase`, `rmdir`, `rd`, `Remove-Item`, `ri`) record `terminal.delete_attempt` and automatically copy existing targets (up to 50 MB per command) to `%LOCALAPPDATA%\LaptopControl\deleted_backups\<timestamp>_<cmd_id>\` (`terminal.file_backed_up`).
- PowerShell execution (`powershell.exe -NoProfile -NonInteractive -Command`, `shell=False`, UTF-8 output) with chunked live stdout/stderr streaming over authenticated `/ws/v1/terminal`.
- Horizontally & vertically scrollable monospace output viewer on Android (clean column alignment without awkward soft-wrapping) and multiline command input.

---

## 2. Files Created and Modified

### Windows Agent
- **Created:** `windows_agent/agent/terminal/__init__.py`
- **Created:** `windows_agent/agent/terminal/terminal_models.py` — Strict Pydantic (`extra="forbid"`) models.
- **Created:** `windows_agent/agent/terminal/terminal_security.py` — Canonical path validation, reparse-point escape guard, PowerShell parser/risk classifier, `extract_delete_targets`, and `backup_delete_targets`.
- **Created:** `windows_agent/agent/terminal/command_executor.py` — Async `create_subprocess_exec` (`shell=False`), PowerShell UTF-8 execution, 256 KB output cap, timeout, and `taskkill /T /F` process-tree cleanup.
- **Created:** `windows_agent/agent/terminal/terminal_session.py` — Runtime command buffers & cancellation state.
- **Created:** `windows_agent/agent/terminal/terminal_manager.py` — Session/command orchestration, idempotency (`client_request_id`), session-level approval, safe `cd`, delete backups, and `/ws/v1/terminal` broadcasting.
- **Modified:** `windows_agent/agent/database/migrations.py` — Added Migration v3 (`terminal_directories`, `terminal_sessions`, `terminal_commands`, `terminal_events`).
- **Modified:** `windows_agent/agent/connection/server.py` — Ed25519-authenticated `/api/v1/terminal/*` REST routes, `/ws/v1/terminal`, lifespan event-loop binding, and revocation/disconnect cleanup.
- **Modified:** `windows_agent/agent/ui/main_window.py` — Added **Terminal Manager** tab (preserving all Phase 1–3C UI in Tab 1).
- **Created:** `windows_agent/tests/test_terminal_manager.py`

### Android App
- **Created:** `android_app/lib/models/terminal_session_model.dart`
- **Created:** `android_app/lib/models/terminal_command_model.dart`
- **Created:** `android_app/lib/services/terminal_service.dart`
- **Created:** `android_app/lib/widgets/terminal_output_panel.dart`
- **Created:** `android_app/lib/screens/terminal_manager_screen.dart`
- **Modified:** `android_app/lib/screens/dashboard_screen.dart` — Added **Terminal Manager** button.
- **Created:** `android_app/test/terminal_manager_test.dart`

---

## 3. API & WebSocket Endpoints (Ed25519-Authenticated)

- `GET /api/v1/terminal/directories`
- `GET /api/v1/terminal/sessions`
- `POST /api/v1/terminal/sessions`
- `GET /api/v1/terminal/sessions/{session_id}`
- `POST /api/v1/terminal/sessions/{session_id}/commands`
- `GET /api/v1/terminal/commands/{command_id}`
- `POST /api/v1/terminal/commands/{command_id}/stop`
- `POST /api/v1/terminal/sessions/{session_id}/close`
- `WS /ws/v1/terminal` (authenticated via signed `terminal.auth` message)

Approve and reject remain **Windows-side only** and are never exposed as Android-callable endpoints.

---

## 4. Usage Steps

1. Start the Windows agent and click **Start Agent**.
2. Open the **Terminal Manager** tab and add one or more approved working directories.
3. On Android, open **Terminal Manager**, choose an approved directory, and tap **New Session**.
4. Enter a single-line or multiline PowerShell command and tap **Run**.
5. Approve the first normal command on Windows; subsequent normal commands in that session execute automatically with live aligned output and exit codes.
6. Any `rm`/`del`/`Remove-Item` command automatically backs up existing targets under `%LOCALAPPDATA%\LaptopControl\deleted_backups\` before deletion.

**Final Decision:** **PASS**
