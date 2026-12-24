# LaptopControl — Phase 6 Security & Privacy Report

**Date:** 2026-12-24  
**Project Root:** `C:\Users\haras\Desktop\AI_agent\app_control\LaptopControl`

---

## 1. Privacy & Access Controls

1. **Authentication & Authorization:**
   - All `/api/v1/media/*` endpoints and `/ws/v1/media` enforce Ed25519 request/frame signatures, active session validation, and device revocation checks.
   - Revoking a device immediately stops any active recording (`stop_for_device`) and blocks further API/WS access.
2. **Explicit Windows Approval & Visible Indicators:**
   - Screen recording requires explicit Windows confirmation (`Confirm Screen Recording` dialog) before `start_recording` is permitted.
   - Windows Agent displays a persistent **SCREEN RECORDING ACTIVE** indicator with live duration, storage usage/warning, **Stop Recording** button, and visible screenshot capture notification (`last_notice`).
   - Windows secure/UAC/login desktops are never captured (`Win32KeyboardDriver().is_secure_desktop()`).
3. **Storage & Path Safety:**
   - Media files are stored under `%LOCALAPPDATA%\LaptopControl\media\{screenshots,recordings,temporary}` (never stored inside SQLite).
   - Full local filesystem paths are never exposed to Android; `MediaStorage.resolve_relative_path()` canonicalizes paths and rejects `..` traversal or escapes.
   - Incomplete temporary files are cleaned up on startup and shutdown; completed user media is never silently deleted.
4. **Preserved Phase 1–5 Policies:**
   - Phase 4 terminal command approval policy and Phase 5 Antigravity controls remain completely unchanged.
   - Trusted-LAN HTTP/WebSocket boundary preserved; TLS/certificate pinning remains for a future security phase.
