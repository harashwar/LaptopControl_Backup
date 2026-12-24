# LaptopControl — Phase 8 Rollback Guide

1. **Revert to Local SQLite Mode:** Unset `MONGODB_URI` or set `LAPTOPCONTROL_DB_BACKEND=sqlite` in `.env` / Render environment. All local SQLite data remains intact because SQLite was never modified or deleted during migration.
2. **Restore SQLite Snapshot (if ever needed):**
   ```powershell
   Copy-Item -Path "C:\Users\haras\Desktop\AI_agent\backups\LaptopControl_Phase8E_SQLite_Backup_2026-12-24_14-25-44\laptopcontrol.db" -Destination "$env:LOCALAPPDATA\LaptopControl\laptopcontrol.db" -Force
   ```
3. **Restore Full Pre-Phase-8 Project (Phase 7 Final Backup):**
   See `C:\Users\haras\Desktop\AI_agent\backups\LaptopControl_Phase7_Final_Backup_2026-12-24_12-20-48\RESTORE_GUIDE.md`.
