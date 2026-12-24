# LaptopControl — Phase 6 Implementation Plan: Screenshot & Screen Recording Sharing

## 1. Prerequisite & Environment Audit
- **Phase 5 Prerequisite:** Verified passing in `test_antigravity_manager.py` (35/35 Windows `pytest` + 19/19 Flutter tests): Antigravity projects/tasks persist across restarts, queue pause/resume works, sequential gating blocks Task 2 until Task 1 completes, and uncertain completion marks `needs_attention` and pauses the queue.
- **Media Capabilities Available:** Python `Pillow` (`ImageGrab`), `PyAV` (`av 19.0.1` with `libx264`, `h264_mf`, `mpeg4`), `numpy`, and `opencv-python`.
- **Flutter Media Packages:** `video_player` and `path_provider` added to `android_app/pubspec.yaml`.

## 2. Phase 6 Architecture
1. **SQLite Migration (v5):** Add `media_items` and `media_events` with indexes and startup cleanup of incomplete `temporary` recordings.
2. **Windows Media Module (`windows_agent/agent/media/`):**
   - `media_models.py`: Strict Pydantic (`extra="forbid"`) models for screenshot/recording requests, status, metadata, and WS events.
   - `media_storage.py`: Manages `%LOCALAPPDATA%\LaptopControl\media\{screenshots,recordings,temporary}`, safe ID/path resolution (rejects traversal), SHA-256 computation, configurable storage warning threshold, and incomplete temp cleanup.
   - `screenshot_manager.py`: Captures primary monitor via `ImageGrab` (blocked on Windows secure/UAC desktop), saves PNG/JPEG preserving aspect ratio, records metadata + SHA-256, never exposes local paths to Android.
   - `screen_recording_manager.py`: Requires explicit Windows approval before recording (`pending_approval` -> `approved` -> `recording` -> `finalizing` -> `ready`), encodes H.264 MP4 (`yuv420p`, `movflags=+faststart`) via `PyAV` (`libx264`, fallback `mpeg4`) at configurable FPS (default 15), prevents concurrent recordings, handles resolution changes/errors, and cleans up on stop/disconnect/revocation/shutdown.
   - `media_service.py`: Facade wiring storage, screenshot, recording, SQLite persistence, and `/ws/v1/media` live recording status/screenshot notification broadcasts.
3. **Backend API & Streaming (`windows_agent/agent/connection/server.py`):**
   - Ed25519-authenticated `/api/v1/media/*` routes (`screenshot`, `recording/request`, `recording/start`, `recording/stop`, `recording/status`, `list`, `{media_id}`, `{media_id}/download` with HTTP `Range` support for seeking & chunked streaming, `{media_id}/delete`), plus `/ws/v1/media`.
4. **Windows PySide6 UI (`windows_agent/agent/ui/main_window.py`):**
   - New **Media & Recording** tab with persistent **SCREEN RECORDING ACTIVE** indicator, recording duration, storage usage/warning, **Stop Recording** button, screenshot capture notification, pending recording approval dialog, and media history table.
5. **Android Flutter UI (`android_app/lib/features/media/`):**
   - `models/media_model.dart`, `services/media_service.dart` (chunked download + progress + cancellation + SHA-256 verification), `widgets/screenshot_grid.dart`, `widgets/recording_card.dart`, `screens/media_screen.dart`, `screens/media_viewer_screen.dart` (zoomable image viewer + `video_player` with seek bar/fullscreen/play-pause), and Dashboard entry.
6. **Verification & Documentation:**
   - Windows & Flutter tests, full Phase 1–5 regression suite, APK build/install on `b281c8f72cf2`, physical-device verification, and all 6 Phase 6 reports.
