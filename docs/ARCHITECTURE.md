# LaptopControl Architecture (Phase 1)

## Overview

LaptopControl is a modular Android-to-Windows remote laptop management platform designed for local Wi-Fi control in Phase 1, with clean extension points for future phases (application adapters, Antigravity integration, task queue, terminal manager, WebRTC screen streaming, input control, and secure internet relay).

## High-Level Component Diagram

```mermaid
flowchart LR
    subgraph Android["Android App (Flutter / Dart)"]
        UI["Screens & Widgets\n(Dark Theme)"]
        Repo["Repositories &\nState Management"]
        Net["Discovery, HTTP Pairing\n& WebSocket Client"]
        SecA["Ed25519 Keypair\n(Secure Storage)"]
    end

    subgraph Windows["Windows Agent (Python 3.12)"]
        GUI["PySide6 Desktop UI\n(QR, Controls, Devices)"]
        API["FastAPI Server\n(REST + WebSocket /ws/v1)"]
        Pair["Pairing & Auth\nService (Ed25519)"]
        Disc["mDNS Announcer\n(_laptopcontrol._tcp.local.)"]
        Sys["System Telemetry\n(psutil + platform)"]
        DB["SQLite Repository\n& Migrations"]
    end

    Net -- "mDNS Discovery" --> Disc
    Net -- "HTTPS/HTTP Pairing\n(/api/v1/pair/*)" --> API
    Net -- "Authenticated WS\n(/ws/v1)" --> API
    API --> Pair
    API --> Sys
    Pair --> DB
    GUI --> Pair
    GUI --> API
```

## Component Responsibilities

### 1. Windows Agent (`windows_agent/`)
- **`agent/ui/`**: PySide6 desktop window showing agent status, start/stop controls, one-time QR pairing dialog, pending pairing approval prompt, paired devices list with revocation, and recent connection events.
- **`agent/connection/`**: FastAPI app, WebSocket `/ws/v1` handler, rate limiter, and session lifecycle manager.
- **`agent/security/`**: Ed25519 signature verification, constant-time challenge comparison, Windows DPAPI helper for local secret protection, and safe error mapping.
- **`agent/pairing/`**: One-time pairing request creation, expiration enforcement, Windows-side approval/rejection, and device registration/revocation.
- **`agent/discovery/`**: `zeroconf` mDNS broadcaster advertising `_laptopcontrol._tcp.local.` on the local LAN.
- **`agent/system/`**: Cross-safe Windows telemetry collector (`psutil` + `platform`) returning device name, OS version, CPU %, RAM %, battery %, charging state, and agent version with graceful `null` handling.
- **`agent/database/`**: SQLite connection manager, versioned SQL migrations, and typed repository classes for `devices`, `pairing_requests`, `sessions`, `settings`, and `connection_events`.

### 2. Android Application (`android_app/`)
- **`lib/core/`**: App theme (premium dark theme + light-theme-ready tokens), constants, logging, and error types.
- **`lib/models/`**: Typed Dart models for protocol envelopes, laptop status, discovered hosts, pairing payloads, and sessions.
- **`lib/services/`**: mDNS discovery client, Ed25519 key manager (`cryptography` + `flutter_secure_storage`), HTTP pairing client, and auto-reconnecting WebSocket client.
- **`lib/repositories/`**: Connection and device state coordination.
- **`lib/screens/` & `lib/widgets/`**: Dashboard, Discovery screen, QR Scanner screen, Pairing confirmation screen, and reusable status cards/indicators.

### 3. Shared Protocol (`shared/protocol/`)
- Versioned JSON envelope (`1.0.0`) documented in `schema.json` and `API_SPECIFICATION.md`.
- Extensible `type` namespace (`auth.*`, `system.*`, `session.*`, `ping`/`pong`) ready for Phase 2+ namespaces (`app.*`, `terminal.*`, `task.*`, `input.*`, `media.*`).
