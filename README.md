# LaptopControl

Remote Laptop Management & Development Automation Platform (**Phase 1**).

## Structure

- `windows_agent/` — Python 3.12+ FastAPI, WebSocket, SQLite, mDNS, and PySide6 desktop agent
- `android_app/` — Flutter / Dart Android application with dark theme, QR pairing, discovery, and live laptop status
- `shared/protocol/` — Versioned JSON WebSocket protocol schema (`1.0.0`)
- `docs/` — Architecture, API specification, security design, database schema, environment inspection, and roadmap
- `scripts/` — Helper scripts for running the Windows agent and test suite

## Quick Start

See [PHASE_1_COMPLETION_REPORT.md](./PHASE_1_COMPLETION_REPORT.md) and [docs/API_SPECIFICATION.md](./docs/API_SPECIFICATION.md) for setup and usage instructions.
