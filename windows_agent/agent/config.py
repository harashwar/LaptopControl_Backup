"""Configuration settings for the LaptopControl agent (local Windows & Render production)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def default_data_dir() -> Path:
    """Return the per-user or environment-configured application data directory."""
    env_dir = os.environ.get("LAPTOPCONTROL_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / ".laptopcontrol"
    return base / "LaptopControl"


def _parse_bool(val: str | None, default: bool = False) -> bool:
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _parse_cors_origins(raw: str | None) -> tuple[str, ...]:
    if not raw or not raw.strip():
        return ()
    return tuple(o.strip() for o in raw.split(",") if o.strip())


def _load_dotenv_if_present() -> None:
    """Load key=value pairs from project .env without overriding existing env vars."""
    candidates = [
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[2] / ".env",
    ]
    for env_path in candidates:
        if not env_path.is_file():
            continue
        try:
            for line in env_path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                k, v = stripped.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k:
                    os.environ.setdefault(k, v)
            break
        except OSError:
            continue


@dataclass(frozen=True)
class AgentConfig:
    """Runtime configuration for the Windows agent and Render ASGI service."""

    host: str = "0.0.0.0"
    port: int = 8765
    db_path: Path = field(default_factory=lambda: default_data_dir() / "laptopcontrol.db")
    environment: str = "development"
    db_backend: str = "sqlite"
    mongodb_uri: str = ""
    mongodb_db_name: str = "laptopcontrol"
    log_level: str = "INFO"
    cors_origins: tuple[str, ...] = ()
    debug: bool = False
    pairing_ttl_seconds: int = 120
    pair_rate_limit_requests: int = 15
    pair_rate_limit_window_seconds: int = 60
    pair_status_rate_limit_requests: int = 60
    pair_status_rate_limit_window_seconds: int = 60
    ws_rate_limit_messages: int = 60
    ws_rate_limit_window_seconds: int = 10
    agent_version: str = "0.1.0"
    protocol_version: str = "1.0.0"

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() == "production"

    @classmethod
    def from_env(cls) -> "AgentConfig":
        """Build configuration from environment variables (Render & local compatible)."""
        _load_dotenv_if_present()
        env_name = os.environ.get("LAPTOPCONTROL_ENV", "development").strip() or "development"
        raw_port = os.environ.get("PORT") or os.environ.get("LAPTOPCONTROL_PORT") or "8765"
        try:
            port = int(raw_port)
        except ValueError:
            port = 8765

        host = os.environ.get("LAPTOPCONTROL_HOST", "0.0.0.0").strip() or "0.0.0.0"

        raw_db_path = os.environ.get("LAPTOPCONTROL_DB_PATH", "").strip()
        db_path = Path(raw_db_path) if raw_db_path else default_data_dir() / "laptopcontrol.db"

        mongo_uri = os.environ.get("MONGODB_URI", "").strip()
        explicit_backend = os.environ.get("LAPTOPCONTROL_DB_BACKEND", "").strip().lower()
        if explicit_backend in ("sqlite", "mongodb"):
            db_backend = explicit_backend
        else:
            db_backend = "mongodb" if mongo_uri else "sqlite"

        mongo_db_name = os.environ.get("MONGODB_DB_NAME", "laptopcontrol").strip() or "laptopcontrol"
        log_level = os.environ.get("LAPTOPCONTROL_LOG_LEVEL", "INFO").strip().upper() or "INFO"
        cors_origins = _parse_cors_origins(os.environ.get("LAPTOPCONTROL_CORS_ORIGINS"))
        is_prod = env_name.lower() == "production"
        debug = False if is_prod else _parse_bool(os.environ.get("LAPTOPCONTROL_DEBUG"), False)

        return cls(
            host=host,
            port=port,
            db_path=db_path,
            environment=env_name,
            db_backend=db_backend,
            mongodb_uri=mongo_uri,
            mongodb_db_name=mongo_db_name,
            log_level=log_level,
            cors_origins=cors_origins,
            debug=debug,
        )
