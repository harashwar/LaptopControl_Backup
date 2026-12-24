# LaptopControl — Phase 7 Implementation Plan

**Project Root:** `C:\Users\haras\Desktop\AI_agent\app_control\LaptopControl`
**Phase:** Phase 7 — File Manager & Laptop System Controls

---

## 1. Baseline & Prerequisites Verified
- **Phase 6 Backup:** `C:\Users\haras\Desktop\AI_agent\backups\LaptopControl_Phase6_Backup_2026-12-24_11-38-30`
- **Windows Agent Baseline:** `38/38` pytest tests passing.
- **Android App Baseline:** `21/21` Flutter widget tests passing.
- **Phases 1–6 Preserved:** No modifications to Phase 4 terminal approval policy, Phase 5 Antigravity queue, or Phase 6 media sharing.

---

## 2. Database Schema (SQLite Migration v6)
Add Migration `6` to `windows_agent/agent/database/migrations.py`:
- `approved_directories` (`dir_id`, `label`, `root_path`, `enabled`, `created_at`, `updated_at`)
- `file_transfer_sessions` (`transfer_id`, `device_id`, `direction`, `root_id`, `rel_path`, `file_name`, `total_bytes`, `transferred_bytes`, `sha256`, `status`, `error_message`, `created_at`, `updated_at`, `completed_at`)
- `file_operation_events` (`id`, `device_id`, `operation`, `root_id`, `target_path`, `status`, `details`, `timestamp`)

---

## 3. Windows Agent Backend

### A. File Manager (`windows_agent/agent/file_manager/`)
- `file_models.py`: Pydantic models for roots, entries, metadata, search results, transfer sessions, and operation requests (`CreateFolderRequest`, `RenameRequest`, `CopyMoveRequest`, `DeleteRequest`, `UploadInitRequest`).
- `file_access_policy.py`:
  - Strict canonical path validation (`os.path.realpath`), blocking `..` traversal, symlink/junction escapes, invalid Windows filenames, protected system dirs (`C:\Windows`, `Program Files`, `ProgramData`, `$Recycle.Bin`, `System Volume Information`), and sensitive credential/app-data dirs (`%LOCALAPPDATA%\LaptopControl`, `.ssh`, `.gnupg`, `.aws`, `.git`, `AppData`).
  - Never accept arbitrary absolute paths from Android — all API calls reference `(root_id, rel_path)` validated against `approved_directories`.
  - Never expose raw Windows filesystem paths in Android-facing responses where avoidable (use `root_id`, `label`, and `rel_path`).
- `file_manager.py`: Approved root discovery, directory listing with sorting/pagination, file metadata, and bounded recursive search within approved roots.
- `file_operations.py`: Create folder, rename, copy, move (same-root or between approved roots, with recursive self-copy prevention and conflict checks), and delete (with confirmation flag; protected from deleting an approved root itself).
- `file_transfer_manager.py`:
  - Chunked streaming download (`GET /api/v1/files/download/{transfer_id}` with HTTP `Range` resume support) and SHA-256 verification.
  - Chunked upload (`POST /api/v1/files/upload/init`, `PUT /api/v1/files/upload/{transfer_id}/chunk`, `POST /api/v1/files/upload/{transfer_id}/complete`) with temp `.part` staging, size limits, SHA-256 check, and atomic rename.
  - Transfer cancellation and cleanup of partial uploads on cancel/disconnect/revocation.
- `file_service.py`: Coordinates DB persistence, policy enforcement, operations, transfers, and audit logging.

### B. System Info & Controls (`windows_agent/agent/system_control/`)
- `system_info.py`: Extends `agent.system.telemetry` with per-drive storage usage (`psutil.disk_partitions` + `disk_usage`), OS/host summary, memory, CPU.
- `power_manager.py`: Read-only battery percentage, AC plugged-in status, time remaining, and power state (`psutil.sensors_battery`). **No shutdown, restart, sleep, or hibernate controls.**
- `volume_manager.py`: Master audio endpoint volume (0–100%) and mute/unmute via Win32 Core Audio COM (`IAudioEndpointVolume` via `ctypes`) — no shell commands.
- `system_service.py`: Unified service + audit logging for volume changes.

### C. Authenticated APIs (`windows_agent/agent/connection/server.py`)
All routes require `require_authenticated_device` (Ed25519 signature + active session + non-revoked device):
- `GET /api/v1/files/roots`
- `GET /api/v1/files/list`
- `GET /api/v1/files/metadata`
- `GET /api/v1/files/search`
- `POST /api/v1/files/folder`
- `POST /api/v1/files/rename`
- `POST /api/v1/files/copy`
- `POST /api/v1/files/move`
- `DELETE /api/v1/files/item`
- `POST /api/v1/files/download/init`
- `GET /api/v1/files/download/{transfer_id}`
- `POST /api/v1/files/upload/init`
- `PUT /api/v1/files/upload/{transfer_id}/chunk`
- `POST /api/v1/files/upload/{transfer_id}/complete`
- `GET /api/v1/files/transfers`
- `POST /api/v1/files/transfers/{transfer_id}/cancel`
- `GET /api/v1/system/info`
- `GET /api/v1/system/storage`
- `GET /api/v1/system/power`
- `GET /api/v1/system/volume`
- `POST /api/v1/system/volume`

### D. Windows PySide6 UI (`windows_agent/agent/ui/main_window.py`)
Add **File Access & System** tab:
- Approved Directories table + **Add Folder...** (`QFileDialog.getExistingDirectory`) + **Revoke** button.
- Active Transfers table + **Cancel** button.
- Recent File & System Audit Events table.
- System Status summary (storage, battery/AC, master volume).

---

## 4. Android Flutter UI (`android_app/lib/features/file_manager/` & System Controls)
- Models: `file_item.dart`, `file_transfer.dart`, `system_status.dart`
- Service: `file_manager_service.dart` (Ed25519 signed REST calls + chunked upload/download + SHA-256 verification)
- Widgets: `file_list_item.dart`, `file_grid_item.dart`, `file_breadcrumb.dart`, `file_transfer_card.dart`
- Screens: `file_manager_screen.dart` (roots, list/grid toggle, sort, search, create folder, rename, copy/move, delete confirmation, upload/download, active transfers), `file_details_screen.dart`, `system_controls_screen.dart` (storage bars, battery/power status, explicit volume slider & mute toggle)
- Dashboard integration in `dashboard_screen.dart`.

---

## 5. Verification Plan
- Windows unit & integration tests (`tests/test_file_manager.py`, `tests/test_system_control.py`).
- Flutter widget tests (`test/file_manager_screen_test.dart`, `test/system_controls_screen_test.dart`).
- `flutter analyze`, `flutter test --no-test-assets`, `flutter build apk --debug --no-pub`.
- Physical device (`b281c8f72cf2`) end-to-end verification & 7 Phase 7 reports.
