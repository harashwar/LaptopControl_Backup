# LaptopControl — Phase 5 Implementation Plan: Antigravity Integration & Automatic Task Queue

## 1. Audit Summary (Phases 1–4)
- **Verified Backup:** `C:\Users\haras\Desktop\AI_agent\backups\LaptopControl_Phase4_Final_Backup_2026-12-24_09-42-00` (`1,721` files, `PRAGMA integrity_check`: `ok`).
- **Baseline Regression Tests:** Windows `pytest`: **32 / 32 PASSED**; Flutter `flutter test --no-test-assets`: **17 / 17 PASSED**.
- **Antigravity Discovery:** `Antigravity IDE` (`6d993b405afd236d`) at `C:\Users\haras\AppData\Local\Programs\Antigravity IDE\Antigravity IDE.exe` with `adapter_type = 'antigravity'`; active workspace appears in the Win32 window title (`<workspace> (Workspace)...`).

## 2. Phase 5 Architecture
1. **SQLite Migration (v4):** Add `antigravity_projects`, `antigravity_tasks`, `antigravity_queue`, and `antigravity_events` with indexes and startup stale-task recovery (`submitting`/`running` -> `needs_attention`).
2. **Windows Antigravity Module (`windows_agent/agent/antigravity/`):**
   - `antigravity_models.py`: Strict Pydantic (`extra="forbid"`) models for status, projects, tasks, and queue state.
   - `antigravity_detector.py`: Detects Antigravity installation, running PIDs, and Win32 window title / active workspace.
   - `antigravity_controller.py`: Visible desktop automation adapter (`SetForegroundWindow`, `Win32KeyboardDriver` chat focus `Ctrl+L` + text + `Enter`, and `Stop Automation` abort flag) + safe project launch (`Antigravity IDE.exe <approved_dir>` with `shell=False`).
   - `antigravity_status.py`: Confidence-based observable status monitor (window presence, foreground/title state, explicit confirmation); marks uncertain tasks `needs_attention`.
   - `antigravity_adapter.py`: High-level adapter coordinating detector, controller, and status monitor.
   - `antigravity_task_manager.py`: Persistent sequential queue (`queued`, `waiting_for_approval`, `submitting`, `running`, `completed`, `failed`, `needs_attention`, `cancelled`, `paused`), Windows-side approval/rejection, idempotency (`client_request_id`), pause/resume/reorder/cancel/retry, and `/ws/v1/antigravity` live updates.
3. **Backend API & WebSocket (`windows_agent/agent/connection/server.py`):**
   - Ed25519-authenticated `/api/v1/antigravity/*` routes and `/ws/v1/antigravity` channel; device revocation and disconnect safety.
   - Preserves Phase 4 terminal command approval policy untouched.
4. **Windows PySide6 UI (`windows_agent/agent/ui/main_window.py`):**
   - New **Antigravity Manager** tab with status, Launch button, Approved Projects (Add/Remove/Open), Pending Prompt Approval, Queue List (Approve/Reject/Complete/Fail/Pause/Resume/Cancel), and Stop Automation button.
5. **Android Flutter UI (`android_app/lib/`):**
   - `antigravity_task_model.dart`, `antigravity_queue_model.dart`, `antigravity_service.dart`, `antigravity_prompt_composer.dart`, `antigravity_task_details.dart`, `antigravity_screen.dart`, and Dashboard entry.
6. **Verification & Documentation:**
   - Windows & Flutter tests, full regression suite, APK build/install on `23076RN4BI` (`b281c8f72cf2`), physical-device verification, and all 5 Phase 5 reports.
