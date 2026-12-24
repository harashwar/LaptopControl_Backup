# LaptopControl — Phase 4 Implementation Plan: Terminal Manager & Restricted Task Execution

## 1. Audit Summary (Phases 1–3C)
- **Baseline Tests:** Windows `pytest`: **26/26 PASSED**; Flutter `flutter test --no-test-assets`: **15/15 PASSED**.
- **Existing Reusable Mechanisms:**
  - `AgentRuntime` (`windows_agent/agent/connection/server.py`) with Ed25519 `require_authenticated_device` (`X-Device-Id`, `X-Session-Id`, `X-Timestamp`, `X-Signature`), active session checks, and device revocation.
  - SQLite transactional migration system (`windows_agent/agent/database/migrations.py`, currently at version 2).
  - PySide6 `MainWindow` (`windows_agent/agent/ui/main_window.py`) with timer-driven approval polling and status bars.
  - Flutter `ConnectionRepository` + `CryptoService` signing (`android_app/lib/services/crypto_service.dart`) and `DashboardScreen` navigation.

## 2. Phase 4 Architecture
1. **SQLite Migration (v3):** Add `terminal_directories`, `terminal_sessions`, `terminal_commands`, and `terminal_events` tables with indexes and startup stale-session recovery.
2. **Windows Terminal Module (`windows_agent/agent/terminal/`):**
   - `terminal_security.py`: Canonical working-directory validation (symlink/junction/traversal escape prevention), safe `shlex` tokenization (`shell=False`), metacharacter blocking, and high-risk command classification.
   - `terminal_models.py`: Strict Pydantic (`extra="forbid"`) request/response and WS message models.
   - `command_executor.py`: Async `create_subprocess_exec` (`shell=False`) with stdout/stderr chunking, 256 KB output cap, per-command timeout, and process-tree termination.
   - `terminal_session.py` & `terminal_manager.py`: Session lifecycle, idempotent command requests (`client_request_id`), Windows-side approval/rejection, concurrent limits, and `/ws/v1/terminal` live streaming.
3. **Backend API & WebSocket (`windows_agent/agent/connection/server.py`):**
   - Ed25519-authenticated REST routes under `/api/v1/terminal/*` and authenticated `/ws/v1/terminal`.
4. **Windows PySide6 UI (`windows_agent/agent/ui/main_window.py`):**
   - Terminal Manager page with Approved Directories (Add/Remove), Active Sessions, Pending Command Approval (with high-risk warning), Live Output Viewer, Stop Command, Close Session, and Stop All Terminal Activity.
5. **Android Flutter UI (`android_app/lib/`):**
   - `terminal_session_model.dart`, `terminal_command_model.dart`, `terminal_service.dart`, `terminal_output_panel.dart`, `terminal_manager_screen.dart`, and Dashboard entry.
6. **Verification & Documentation:**
   - Windows & Flutter unit/widget tests, full regression suite, APK build/install on `23076RN4BI` (`b281c8f72cf2`), real-device verification, and `PHASE4_*_REPORT.md` deliverables.
