# LaptopControl — Phase 8 Hybrid Storage Architecture

**Project Root:** `C:\Users\haras\Desktop\AI_agent\app_control\LaptopControl`
**Architecture:** Local-First SQLite + MongoDB Atlas + Render Backend + Flutter Client

---

## 1. System Overview

LaptopControl uses a **local-first hybrid database architecture**:

1. **SQLite (Local Source of Truth on Windows):**
   - Stores all operational data locally (`%LOCALAPPDATA%\LaptopControl\laptopcontrol.db`).
   - All local features (pairing, applications, remote desktop, terminal, Antigravity, media, file manager, system controls) continue working **100% offline** without internet access.
   - Records local mutations atomically into a transactional **`sync_outbox`** table in the same SQLite transaction.

2. **MongoDB Atlas (Cloud Shared & Synchronized Store):**
   - Stores synchronized user settings, paired device registrations, pairing metadata, synchronized sessions, connection events, application metadata/events, and approved shared metadata.
   - Never accessed directly by Flutter; accessed exclusively by the Render/Windows backend via `MONGODB_URI`.

3. **Render (Central Cloud API & Sync Coordinator):**
   - Runs the headless FastAPI ASGI application (`windows_agent/asgi.py`) bound to `0.0.0.0:$PORT`.
   - Exposes authenticated synchronization endpoints (`/api/v1/sync/*`), health checks (`/health`, `/api/v1/health`), and device/session APIs over HTTPS/WSS.

4. **Flutter Android Client:**
   - Supports both **Local LAN** (`http://<host>:<port>`, `ws://...`) and **Production Render** (`https://<service>.onrender.com`, `wss://...`).
   - Displays synchronization status (pending count, last sync timestamp, failed sync indicator, manual retry, automatic retry on connectivity return).
   - Never connects directly to MongoDB.

---

## 2. Security & Privacy Boundaries
- **Sensitive Local-Only Data:** Raw terminal command outputs, local filesystem paths (`approved_directories.root_path`, `terminal_directories.path`), and local media binary files remain on the Windows host unless an explicit opt-in policy is enabled.
- **No Auto-Delete on Sync:** Local SQLite records are **never** deleted after being uploaded to MongoDB Atlas.
- **Stable UUIDs:** Every synchronized record carries a globally unique `sync_id` (UUID v4) and monotonic `version` integer so synchronization never relies on SQLite `AUTOINCREMENT` IDs.
