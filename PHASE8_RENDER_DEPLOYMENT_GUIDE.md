# LaptopControl — Render Deployment Guide

## 1. Repository Preparation
1. Ensure `.env` and `*.db` are **not** committed (covered by root `.gitignore`).
2. Push your verified repository to GitHub/GitLab.

## 2. Render Dashboard Configuration (Using `render.yaml` or Manual Web Service)
- **Service Type:** Web Service (Python)
- **Root Directory:** `windows_agent`
- **Build Command:** `pip install -r requirements.txt` *(uses `PySide6; sys_platform == "win32"` so Linux skips GUI dependencies)*
- **Start Command:** `uvicorn asgi:app --host 0.0.0.0 --port $PORT`
- **Health Check Path:** `/health`

## 3. Environment Variables to Set Manually in Render
- `LAPTOPCONTROL_ENV` = `production`
- `LAPTOPCONTROL_HOST` = `0.0.0.0`
- `LAPTOPCONTROL_DB_BACKEND` = `mongodb`
- `MONGODB_DB_NAME` = `laptopcontrol`
- `LAPTOPCONTROL_LOG_LEVEL` = `INFO`
- `MONGODB_URI` = *(paste your MongoDB Atlas `mongodb+srv://...` connection string as a Secret)*
- `LAPTOPCONTROL_CORS_ORIGINS` = *(optional comma-separated origins, or leave unset for mobile-only)*

## 4. Post-Deploy Verification
1. Open `https://<your-service>.onrender.com/health` and confirm `"status": "ok"`, `"mongo_connected": true`.
2. In the Flutter Android app, open **Cloud Sync Status** or build with `--dart-define=LAPTOPCONTROL_BACKEND_URL=https://<your-service>.onrender.com`.
