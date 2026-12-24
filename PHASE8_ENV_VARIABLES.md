# LaptopControl — Phase 8 Environment Variables

| Variable | Required? | Secret? | Default / Example | Purpose |
|---|---|---|---|---|
| `MONGODB_URI` | Required (Prod) | **YES** | `mongodb+srv://...` | MongoDB Atlas connection string (set manually in Render / local `.env`) |
| `MONGODB_DB_NAME` | Optional | No | `laptopcontrol` | Target MongoDB database name |
| `LAPTOPCONTROL_ENV` | Optional | No | `development` / `production` | Enables production hardening (`debug=False`) |
| `PORT` | Auto (Render) | No | `8765` | Dynamic HTTP port assigned by Render |
| `LAPTOPCONTROL_HOST` | Optional | No | `0.0.0.0` | Bind address |
| `LAPTOPCONTROL_DB_BACKEND` | Optional | No | `sqlite` (or `mongodb` when `MONGODB_URI` set) | Selects primary cloud backend |
| `LAPTOPCONTROL_LOG_LEVEL` | Optional | No | `INFO` | Structured JSON stdout logging level |
| `LAPTOPCONTROL_CORS_ORIGINS` | Optional | No | `""` | Comma-separated allowed CORS origins |
| `LAPTOPCONTROL_DATA_DIR` | Optional | No | `%LOCALAPPDATA%\LaptopControl` | Local SQLite & staging directory |
