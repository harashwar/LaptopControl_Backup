# LaptopControl — Phase 5 Security Report

**Date:** 2026-12-24  
**Project Root:** `C:\Users\haras\Desktop\AI_agent\app_control\LaptopControl`

---

## 1. Security Controls

1. **Authentication & Device Binding:**
   - All `/api/v1/antigravity/*` endpoints require valid Ed25519 signatures (`X-Device-Id`, `X-Session-Id`, `X-Timestamp`, `X-Signature`), active session verification, and device revocation checks.
   - `/ws/v1/antigravity` requires a signed `antigravity.auth` frame within a 60-second timestamp window.
   - Revoking a device immediately stops Antigravity automation and blocks further API/WS requests.
2. **Approved Project Directory Enforcement:**
   - Projects can only be registered from the Windows Agent UI (`antigravity_projects`), using `canonicalize_approved_directory` and `validate_working_directory` (rejects `..` traversal, nonexistent paths, and symlink/junction escapes).
   - Android cannot submit arbitrary filesystem paths.
3. **Visible Automation & Approval Gate:**
   - Every prompt submission requires explicit Windows-side approval (`Confirm Antigravity Prompt Submission`).
   - Automation runs visibly on the Windows desktop and aborts immediately when **Stop Automation** is clicked or if a Windows secure/UAC desktop is active.
   - No arbitrary shell execution through the prompt adapter; no reading of private Antigravity databases or credentials.
4. **Preserved Phase 1–4 Policies:**
   - Phase 4 terminal command approval policy (`format`, `diskpart`, `bcdedit`, `shutdown`, `restart`, `Restart-Computer`, `Stop-Computer` only; `rm` with auto-backup) remains completely intact.
   - Trusted-LAN HTTP/WebSocket boundary preserved; TLS/certificate pinning remains for a future security phase.
