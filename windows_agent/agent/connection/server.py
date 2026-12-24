"""FastAPI application and REST/WebSocket routes for the Windows agent."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from agent import PROTOCOL_VERSION, __version__
from agent.antigravity.antigravity_adapter import AntigravityAdapter
from agent.antigravity.antigravity_detector import AntigravityDetector
from agent.antigravity.antigravity_models import (
    ReorderTaskRequest,
    SubmitAntigravityTaskRequest,
)
from agent.antigravity.antigravity_task_manager import AntigravityTaskManager
from agent.apps.manager import ApplicationManager, ApplicationManagerError
from agent.config import AgentConfig
from agent.connection.ws_manager import WebSocketSessionManager
from agent.database.mongo_client import MongoDatabaseManager
from agent.database.mongo_repositories import (
    MongoConnectionEventRepository,
    MongoDeviceRepository,
    MongoPairingRepository,
    MongoSessionRepository,
    MongoSettingsRepository,
)
from agent.file_manager.file_access_policy import FileSecurityError
from agent.file_manager.file_models import (
    CopyMoveRequest,
    CreateFolderRequest,
    DeleteItemRequest,
    DownloadInitRequest,
    RenameItemRequest,
    UploadInitRequest,
)
from agent.file_manager.file_service import FileService
from agent.input.input_manager import InputControlManager, InputManagerError
from agent.system_control.system_models import MediaControlRequest, SetVolumeRequest
from agent.system_control.system_service import SystemService
from agent.system_control.volume_manager import UnsupportedPlatformError, VolumeError
from agent.input.input_models import ControlSessionResponse
from agent.logging_setup import configure_logging, get_logger
from agent.sync.sync_engine import SyncEngine
from agent.sync.sync_models import SyncPushRequest
from agent.sync.sync_policies import SyncPolicyError
from agent.media.media_models import (
    RecordingRequest,
    RecordingStartRequest,
    RecordingStopRequest,
    ScreenshotRequest,
)
from agent.media.media_service import MediaService
from agent.media.media_storage import MediaStorageError, MediaUnsupportedError
from agent.stream.manager import ScreenStreamManager, StreamManagerError
from agent.terminal.terminal_manager import TerminalManager
from agent.terminal.terminal_models import (
    CreateTerminalSessionRequest,
    SubmitCommandRequest,
)
from agent.terminal.terminal_security import TerminalSecurityError

logger = get_logger("connection.server")
from agent.database.repositories import (
    ApplicationRepository,
    ConnectionEventRepository,
    Database,
    DeviceRecord,
    DeviceRepository,
    PairingRepository,
    SessionRepository,
    SettingsRepository,
)
from agent.pairing.service import PairingError, PairingService
from agent.security.crypto import verify_ed25519_signature
from agent.security.rate_limiter import SlidingWindowRateLimiter


class PairRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pairing_id: str = Field(min_length=1, max_length=64)
    challenge: str = Field(min_length=1, max_length=256)
    device_name: str = Field(min_length=1, max_length=80)
    device_model: Optional[str] = Field(default=None, max_length=80)
    public_key: str = Field(min_length=1, max_length=128)
    proof: str = Field(min_length=1, max_length=256)


class ManagedAppDto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    adapter_type: str
    display_name: str
    source: str
    publisher: Optional[str] = None
    version: Optional[str] = None
    is_approved: bool
    is_available: bool
    running: bool
    process_count: int


class AppListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    protocol_version: str
    apps: list[ManagedAppDto]


class AppStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    protocol_version: str
    app: ManagedAppDto


class AppActionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    protocol_version: str
    app_id: str
    success: bool
    status: str
    message: str
    running: bool


class StreamSessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    protocol_version: str
    stream_id: str
    status: str
    device_id: str
    resolution: str
    fps: float


@dataclass
class AgentRuntime:
    """Shared dependency container for FastAPI and PySide6 UI."""

    config: AgentConfig
    db: Database
    settings_repo: SettingsRepository
    device_repo: DeviceRepository
    pairing_repo: PairingRepository
    session_repo: SessionRepository
    event_repo: ConnectionEventRepository
    pairing_service: PairingService
    ws_manager: WebSocketSessionManager
    app_repo: ApplicationRepository
    app_manager: ApplicationManager
    stream_manager: ScreenStreamManager
    input_manager: InputControlManager
    terminal_manager: TerminalManager
    antigravity_manager: AntigravityTaskManager
    media_service: MediaService
    file_service: FileService
    system_service: SystemService
    sync_engine: SyncEngine
    mongo_manager: Optional[MongoDatabaseManager]
    pair_rate_limiter: SlidingWindowRateLimiter
    pair_status_rate_limiter: SlidingWindowRateLimiter
    agent_id: str

    @classmethod
    def create(
        cls,
        config: Optional[AgentConfig] = None,
        *,
        mongo_manager: Optional[MongoDatabaseManager] = None,
    ) -> "AgentRuntime":
        cfg = config or AgentConfig()
        db = Database(cfg.db_path)

        resolved_mongo = mongo_manager
        if resolved_mongo is None and cfg.mongodb_uri:
            resolved_mongo = MongoDatabaseManager(uri=cfg.mongodb_uri, db_name=cfg.mongodb_db_name)

        if cfg.db_backend == "mongodb" and resolved_mongo is not None and resolved_mongo.is_configured:
            try:
                mongo_db = resolved_mongo.db
                try:
                    resolved_mongo.ensure_indexes()
                except Exception as exc:
                    logger.warning(
                        "MongoDB index init deferred (offline/unreachable)",
                        extra={"extra_data": {"error": type(exc).__name__}},
                    )
                settings_repo: Any = MongoSettingsRepository(mongo_db)
                device_repo: Any = MongoDeviceRepository(mongo_db)
                pairing_repo: Any = MongoPairingRepository(mongo_db)
                session_repo: Any = MongoSessionRepository(mongo_db)
                event_repo: Any = MongoConnectionEventRepository(mongo_db)
            except Exception as exc:
                logger.warning(
                    "MongoDB auth store unavailable; falling back to SQLite",
                    extra={"extra_data": {"error": type(exc).__name__}},
                )
                settings_repo = SettingsRepository(db)
                device_repo = DeviceRepository(db)
                pairing_repo = PairingRepository(db)
                session_repo = SessionRepository(db)
                event_repo = ConnectionEventRepository(db)
        else:
            settings_repo = SettingsRepository(db)
            device_repo = DeviceRepository(db)
            pairing_repo = PairingRepository(db)
            session_repo = SessionRepository(db)
            event_repo = ConnectionEventRepository(db)

        app_repo = ApplicationRepository(db)
        agent_id = settings_repo.get_or_create_agent_id()

        ws_limiter = SlidingWindowRateLimiter(
            max_requests=cfg.ws_rate_limit_messages,
            window_seconds=cfg.ws_rate_limit_window_seconds,
        )
        pair_limiter = SlidingWindowRateLimiter(
            max_requests=cfg.pair_rate_limit_requests,
            window_seconds=cfg.pair_rate_limit_window_seconds,
        )
        pair_status_limiter = SlidingWindowRateLimiter(
            max_requests=cfg.pair_status_rate_limit_requests,
            window_seconds=cfg.pair_status_rate_limit_window_seconds,
        )
        stream_manager = ScreenStreamManager(event_repo=event_repo)
        input_manager = InputControlManager(
            event_repo=event_repo,
            device_repo=device_repo,
            session_repo=session_repo,
        )
        terminal_manager = TerminalManager(
            conn=db._conn,
            device_repo=device_repo,
            session_repo=session_repo,
        )
        antigravity_manager = AntigravityTaskManager(
            conn=db._conn,
            device_repo=device_repo,
            session_repo=session_repo,
            adapter=AntigravityAdapter(detector=AntigravityDetector(app_repo=app_repo)),
        )
        media_service = MediaService(
            conn=db._conn,
            device_repo=device_repo,
            session_repo=session_repo,
        )
        file_service = FileService(db=db)
        system_service = SystemService(db=db)
        if resolved_mongo is not None and cfg.db_backend != "mongodb":
            try:
                resolved_mongo.ensure_indexes()
            except Exception as exc:
                logger.warning(
                    "MongoDB index init deferred (offline/unreachable)",
                    extra={"extra_data": {"error": type(exc).__name__}},
                )
        sync_engine = SyncEngine(db=db, mongo_manager=resolved_mongo, agent_id=agent_id)

        def _on_ws_session_ended(ws_sess_id: str, reason: str) -> None:
            stream_manager.stop_for_ws_session(ws_sess_id, reason=reason)
            input_manager.stop_for_ws_session(ws_sess_id, reason=reason)

        def _on_dev_revoked_ws(dev_id: str, reason: str) -> None:
            stream_manager.stop_for_device(dev_id, reason=reason)
            input_manager.stop_for_device(dev_id, reason=reason)
            antigravity_manager.stop_automation()
            media_service.stop_for_device(dev_id)
            file_service.transfers.cancel_device_transfers(dev_id)
            try:
                import asyncio
                loop = asyncio.get_running_loop()
                loop.create_task(terminal_manager.stop_for_device(dev_id, reason=reason))
            except RuntimeError:
                pass

        ws_manager = WebSocketSessionManager(
            agent_id=agent_id,
            device_repo=device_repo,
            session_repo=session_repo,
            event_repo=event_repo,
            ws_rate_limiter=ws_limiter,
            on_session_ended=_on_ws_session_ended,
            on_device_revoked=_on_dev_revoked_ws,
        )

        def _on_revoked(dev_id: str) -> None:
            ws_manager.disconnect_device(dev_id)
            stream_manager.stop_for_device(dev_id, reason="Device revoked from Windows")
            input_manager.stop_for_device(dev_id, reason="Device revoked from Windows")
            antigravity_manager.stop_automation()
            media_service.stop_for_device(dev_id)
            file_service.transfers.cancel_device_transfers(dev_id)
            try:
                import asyncio
                loop = asyncio.get_running_loop()
                loop.create_task(terminal_manager.stop_for_device(dev_id, reason="Device revoked from Windows"))
            except RuntimeError:
                pass

        pairing_service = PairingService(
            agent_id=agent_id,
            port=cfg.port,
            protocol_version=cfg.protocol_version,
            pairing_ttl_seconds=cfg.pairing_ttl_seconds,
            pairing_repo=pairing_repo,
            device_repo=device_repo,
            event_repo=event_repo,
            on_device_revoked=_on_revoked,
        )
        app_manager = ApplicationManager(app_repo=app_repo)
        return cls(
            config=cfg,
            db=db,
            settings_repo=settings_repo,
            device_repo=device_repo,
            pairing_repo=pairing_repo,
            session_repo=session_repo,
            event_repo=event_repo,
            pairing_service=pairing_service,
            ws_manager=ws_manager,
            app_repo=app_repo,
            app_manager=app_manager,
            stream_manager=stream_manager,
            input_manager=input_manager,
            terminal_manager=terminal_manager,
            antigravity_manager=antigravity_manager,
            media_service=media_service,
            file_service=file_service,
            system_service=system_service,
            sync_engine=sync_engine,
            mongo_manager=resolved_mongo,
            pair_rate_limiter=pair_limiter,
            pair_status_rate_limiter=pair_status_limiter,
            agent_id=agent_id,
        )


def create_app(runtime: AgentRuntime) -> FastAPI:
    """Create the FastAPI application wired to the given AgentRuntime."""
    import asyncio
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        configure_logging(runtime.config.log_level)
        loop = asyncio.get_running_loop()
        runtime.terminal_manager.set_event_loop(loop)
        runtime.antigravity_manager.set_event_loop(loop)
        runtime.media_service.set_event_loop(loop)
        if runtime.mongo_manager is not None and runtime.mongo_manager.is_configured:
            runtime.sync_engine.start_background_sync(loop)
        try:
            yield
        finally:
            await runtime.sync_engine.stop_background_sync()
            runtime.antigravity_manager.stop_automation()
            runtime.media_service.stop_all()
            await runtime.terminal_manager.stop_all()
            if runtime.mongo_manager is not None:
                runtime.mongo_manager.close()

    app = FastAPI(
        title="LaptopControl Agent",
        version=__version__,
        debug=runtime.config.debug,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )

    if runtime.config.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(runtime.config.cors_origins),
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "X-Device-Id", "X-Session-Id", "X-Timestamp", "X-Signature"],
        )

    @app.exception_handler(PairingError)
    async def pairing_error_handler(_: Request, exc: PairingError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(ApplicationManagerError)
    async def app_error_handler(_: Request, exc: ApplicationManagerError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(StreamManagerError)
    async def stream_error_handler(_: Request, exc: StreamManagerError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(InputManagerError)
    async def input_error_handler(_: Request, exc: InputManagerError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(HTTPException)
    async def http_error_handler(_: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "UNAUTHORIZED", "message": str(exc.detail)}
        return JSONResponse(status_code=exc.status_code, content={"error": detail})

    @app.exception_handler(Exception)
    async def generic_error_handler(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "INTERNAL_ERROR", "message": "Internal server error"}},
        )

    @app.get("/health")
    @app.get("/api/v1/health")
    async def health() -> dict:
        db_ok = False
        try:
            row = runtime.db.query_one("SELECT 1")
            db_ok = row is not None
        except Exception:
            db_ok = False
        mongo_ok = runtime.mongo_manager.ping() if (runtime.mongo_manager and runtime.mongo_manager.is_configured) else False
        return {
            "status": "ok" if db_ok else "degraded",
            "environment": runtime.config.environment,
            "database_backend": runtime.config.db_backend,
            "sqlite_ok": db_ok,
            "mongo_connected": mongo_ok,
            "agent_version": __version__,
            "protocol_version": PROTOCOL_VERSION,
        }

    @app.post("/api/v1/pair/request")
    async def pair_request(body: PairRequestBody, request: Request) -> JSONResponse:
        remote_ip = request.client.host if request.client else "unknown"
        if not runtime.pair_rate_limiter.allow(remote_ip):
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": "10"},
                content={"error": {"code": "RATE_LIMITED", "message": "Too many pairing attempts"}},
            )
        rec = runtime.pairing_service.submit_pairing_request(
            pairing_id=body.pairing_id,
            challenge=body.challenge,
            device_name=body.device_name,
            device_model=body.device_model,
            public_key=body.public_key,
            proof=body.proof,
            remote_ip=remote_ip,
        )
        return JSONResponse(
            status_code=200,
            content={
                "pairing_id": rec.id,
                "status": rec.status,
                "expires_at": rec.expires_at,
            },
        )

    @app.get("/api/v1/pair/status/{pairing_id}")
    async def pair_status(pairing_id: str, request: Request) -> JSONResponse:
        remote_ip = request.client.host if request.client else "unknown"
        if not runtime.pair_status_rate_limiter.allow(remote_ip):
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": "5"},
                content={"error": {"code": "RATE_LIMITED", "message": "Too many status checks"}},
            )
        rec = runtime.pairing_service.get_pairing_status(pairing_id)
        import socket

        return JSONResponse(
            status_code=200,
            content={
                "pairing_id": rec.id,
                "status": rec.status,
                "device_id": rec.device_id,
                "agent_id": runtime.agent_id,
                "agent_name": socket.gethostname() or "Windows-PC",
            },
        )

    async def require_authenticated_device(
        request: Request,
        x_device_id: Optional[str] = Header(default=None),
        x_session_id: Optional[str] = Header(default=None),
        x_timestamp: Optional[str] = Header(default=None),
        x_signature: Optional[str] = Header(default=None),
    ) -> DeviceRecord:
        if not x_device_id or not x_session_id or not x_timestamp or not x_signature:
            raise HTTPException(
                status_code=401,
                detail={"code": "AUTH_REQUIRED", "message": "Missing device authentication headers"},
            )
        device = runtime.device_repo.get_by_id(x_device_id)
        if device is None:
            raise HTTPException(
                status_code=401,
                detail={"code": "UNKNOWN_DEVICE", "message": "Unknown device"},
            )
        if device.status != "active":
            raise HTTPException(
                status_code=403,
                detail={"code": "DEVICE_REVOKED", "message": "Device access has been revoked"},
            )
        session = runtime.session_repo.get_by_id(x_session_id)
        if session is None or session.device_id != device.id or session.status != "active":
            raise HTTPException(
                status_code=401,
                detail={"code": "INVALID_SESSION", "message": "Active authenticated session required"},
            )
        try:
            req_ts = datetime.fromisoformat(x_timestamp.replace("Z", "+00:00"))
            if req_ts.tzinfo is None:
                req_ts = req_ts.replace(tzinfo=timezone.utc)
        except ValueError:
            raise HTTPException(
                status_code=401,
                detail={"code": "INVALID_TIMESTAMP", "message": "Invalid timestamp format"},
            )
        skew = abs((datetime.now(timezone.utc) - req_ts).total_seconds())
        if skew > 120:
            raise HTTPException(
                status_code=401,
                detail={"code": "TIMESTAMP_EXPIRED", "message": "Request timestamp outside allowed window"},
            )
        signed_payload = f"{request.method}|{request.url.path}|{x_timestamp}|{x_session_id}".encode("utf-8")
        if not verify_ed25519_signature(device.public_key, signed_payload, x_signature):
            raise HTTPException(
                status_code=401,
                detail={"code": "INVALID_SIGNATURE", "message": "Signature verification failed"},
            )
        runtime.session_repo.touch(session.id)
        return device

    @app.get("/api/v1/apps", response_model=AppListResponse)
    async def list_apps(_device: DeviceRecord = Depends(require_authenticated_device)) -> AppListResponse:
        views = runtime.app_manager.list_approved_with_status()
        return AppListResponse(
            protocol_version=PROTOCOL_VERSION,
            apps=[
                ManagedAppDto(
                    id=v.record.id,
                    adapter_type=v.record.adapter_type,
                    display_name=v.record.display_name,
                    source=v.record.source,
                    publisher=v.record.publisher,
                    version=v.record.version,
                    is_approved=v.record.is_approved,
                    is_available=v.runtime.available,
                    running=v.runtime.running,
                    process_count=v.runtime.process_count,
                )
                for v in views
            ],
        )

    @app.get("/api/v1/apps/{app_id}/status", response_model=AppStatusResponse)
    async def app_status(
        app_id: str,
        _device: DeviceRecord = Depends(require_authenticated_device),
    ) -> AppStatusResponse:
        v = runtime.app_manager.get_status(app_id)
        return AppStatusResponse(
            protocol_version=PROTOCOL_VERSION,
            app=ManagedAppDto(
                id=v.record.id,
                adapter_type=v.record.adapter_type,
                display_name=v.record.display_name,
                source=v.record.source,
                publisher=v.record.publisher,
                version=v.record.version,
                is_approved=v.record.is_approved,
                is_available=v.runtime.available,
                running=v.runtime.running,
                process_count=v.runtime.process_count,
            ),
        )

    @app.post("/api/v1/apps/{app_id}/launch", response_model=AppActionResponse)
    async def launch_app(
        app_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> AppActionResponse:
        res = runtime.app_manager.launch_app(app_id, device_id=device.id)
        return AppActionResponse(
            protocol_version=PROTOCOL_VERSION,
            app_id=app_id,
            success=res.success,
            status=res.status,
            message=res.message,
            running=res.running,
        )

    @app.post("/api/v1/apps/{app_id}/close", response_model=AppActionResponse)
    async def close_app(
        app_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> AppActionResponse:
        res = runtime.app_manager.close_app(app_id, device_id=device.id)
        return AppActionResponse(
            protocol_version=PROTOCOL_VERSION,
            app_id=app_id,
            success=res.success,
            status=res.status,
            message=res.message,
            running=res.running,
        )

    @app.post("/api/v1/stream/request", response_model=StreamSessionResponse)
    async def request_stream(
        x_session_id: Optional[str] = Header(default=None),
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> StreamSessionResponse:
        sess = runtime.stream_manager.request_stream(
            device_id=device.id,
            device_name=device.device_name,
            ws_session_id=x_session_id or "",
        )
        return StreamSessionResponse(
            protocol_version=PROTOCOL_VERSION,
            stream_id=sess.stream_id,
            status=sess.status,
            device_id=sess.device_id,
            resolution=sess.resolution,
            fps=sess.fps,
        )

    @app.get("/api/v1/stream/{stream_id}/status", response_model=StreamSessionResponse)
    async def stream_status(
        stream_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> StreamSessionResponse:
        sess = runtime.stream_manager.get_session(stream_id)
        if sess.device_id != device.id:
            raise HTTPException(
                status_code=403,
                detail={"code": "FORBIDDEN", "message": "Stream belongs to another device"},
            )
        return StreamSessionResponse(
            protocol_version=PROTOCOL_VERSION,
            stream_id=sess.stream_id,
            status=sess.status,
            device_id=sess.device_id,
            resolution=sess.resolution,
            fps=sess.fps,
        )

    @app.post("/api/v1/stream/{stream_id}/stop", response_model=StreamSessionResponse)
    async def stop_stream(
        stream_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> StreamSessionResponse:
        sess = runtime.stream_manager.get_session(stream_id)
        if sess.device_id != device.id:
            raise HTTPException(
                status_code=403,
                detail={"code": "FORBIDDEN", "message": "Stream belongs to another device"},
            )
        stopped = runtime.stream_manager.stop_stream(stream_id, reason="Stopped by Android device")
        assert stopped is not None
        return StreamSessionResponse(
            protocol_version=PROTOCOL_VERSION,
            stream_id=stopped.stream_id,
            status=stopped.status,
            device_id=stopped.device_id,
            resolution=stopped.resolution,
            fps=stopped.fps,
        )

    @app.websocket("/ws/v1/stream")
    async def websocket_stream_endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        qp = websocket.query_params
        stream_id = qp.get("stream_id", "")
        device_id = qp.get("device_id", "")
        session_id = qp.get("session_id", "")
        ts = qp.get("ts", "")
        sig = qp.get("sig", "")
        if not stream_id or not device_id or not session_id or not ts or not sig:
            logger.warning("Stream WS rejected: missing params")
            await websocket.close(code=4001, reason="Missing stream authentication parameters")
            return
        device = runtime.device_repo.get_by_id(device_id)
        if device is None or device.status != "active":
            logger.warning("Stream WS rejected: unauthorized device %s", device_id)
            await websocket.close(code=4003, reason="Unauthorized or revoked device")
            return
        ws_sess = runtime.session_repo.get_by_id(session_id)
        if ws_sess is None or ws_sess.device_id != device.id or ws_sess.status != "active":
            logger.warning("Stream WS rejected: inactive session %s", session_id)
            await websocket.close(code=4001, reason="Active authenticated session required")
            return
        try:
            req_ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            if req_ts.tzinfo is None:
                req_ts = req_ts.replace(tzinfo=timezone.utc)
            if abs((datetime.now(timezone.utc) - req_ts).total_seconds()) > 120:
                logger.warning("Stream WS rejected: expired ts %s", ts)
                await websocket.close(code=4001, reason="Stream signature expired")
                return
        except ValueError:
            logger.warning("Stream WS rejected: invalid ts %s", ts)
            await websocket.close(code=4001, reason="Invalid timestamp")
            return
        signed = f"STREAM|{stream_id}|{session_id}|{ts}".encode("utf-8")
        if not verify_ed25519_signature(device.public_key, signed, sig):
            logger.warning("Stream WS rejected: invalid signature")
            await websocket.close(code=4001, reason="Invalid stream signature")
            return
        try:
            sess = runtime.stream_manager.get_session(stream_id)
        except StreamManagerError:
            logger.warning("Stream WS rejected: stream not found %s", stream_id)
            await websocket.close(code=4004, reason="Stream not found")
            return
        if sess.device_id != device.id or sess.ws_session_id != session_id:
            logger.warning("Stream WS rejected: session mismatch")
            await websocket.close(code=4003, reason="Stream session mismatch")
            return
        logger.info("Stream WS authenticated for stream %s", stream_id)
        await runtime.stream_manager.stream_over_websocket(stream_id, websocket)

    @app.post("/api/v1/input/request", response_model=ControlSessionResponse)
    async def request_input_control(
        x_session_id: Optional[str] = Header(default=None),
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> ControlSessionResponse:
        sess = runtime.input_manager.request_control(
            device_id=device.id,
            device_name=device.device_name,
            ws_session_id=x_session_id or "",
        )
        return ControlSessionResponse(
            protocol_version=PROTOCOL_VERSION,
            control_id=sess.control_id,
            status=sess.status,
            device_id=sess.device_id,
            device_name=sess.device_name,
        )

    @app.get("/api/v1/input/{control_id}/status", response_model=ControlSessionResponse)
    async def input_control_status(
        control_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> ControlSessionResponse:
        sess = runtime.input_manager.get_session(control_id)
        if sess.device_id != device.id:
            raise HTTPException(
                status_code=403,
                detail={"code": "FORBIDDEN", "message": "Control session belongs to another device"},
            )
        return ControlSessionResponse(
            protocol_version=PROTOCOL_VERSION,
            control_id=sess.control_id,
            status=sess.status,
            device_id=sess.device_id,
            device_name=sess.device_name,
        )

    @app.post("/api/v1/input/{control_id}/stop", response_model=ControlSessionResponse)
    async def stop_input_control(
        control_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> ControlSessionResponse:
        sess = runtime.input_manager.get_session(control_id)
        if sess.device_id != device.id:
            raise HTTPException(
                status_code=403,
                detail={"code": "FORBIDDEN", "message": "Control session belongs to another device"},
            )
        stopped = runtime.input_manager.stop_control(control_id, reason="Stopped by Android device")
        assert stopped is not None
        return ControlSessionResponse(
            protocol_version=PROTOCOL_VERSION,
            control_id=stopped.control_id,
            status=stopped.status,
            device_id=stopped.device_id,
            device_name=stopped.device_name,
        )

    @app.post("/api/v1/keyboard/request", response_model=ControlSessionResponse)
    async def request_keyboard_control(
        x_session_id: Optional[str] = Header(default=None),
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> ControlSessionResponse:
        sess = runtime.input_manager.request_keyboard(
            device_id=device.id,
            device_name=device.device_name,
            ws_session_id=x_session_id or "",
        )
        return ControlSessionResponse(
            protocol_version=PROTOCOL_VERSION,
            control_id=sess.control_id,
            status=sess.status,
            device_id=sess.device_id,
            device_name=sess.device_name,
        )

    @app.get("/api/v1/keyboard/{keyboard_id}/status", response_model=ControlSessionResponse)
    async def keyboard_control_status(
        keyboard_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> ControlSessionResponse:
        sess = runtime.input_manager.get_keyboard_session(keyboard_id)
        if sess.device_id != device.id:
            raise HTTPException(
                status_code=403,
                detail={"code": "FORBIDDEN", "message": "Keyboard session belongs to another device"},
            )
        return ControlSessionResponse(
            protocol_version=PROTOCOL_VERSION,
            control_id=sess.control_id,
            status=sess.status,
            device_id=sess.device_id,
            device_name=sess.device_name,
        )

    @app.post("/api/v1/keyboard/{keyboard_id}/stop", response_model=ControlSessionResponse)
    async def stop_keyboard_control(
        keyboard_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> ControlSessionResponse:
        sess = runtime.input_manager.get_keyboard_session(keyboard_id)
        if sess.device_id != device.id:
            raise HTTPException(
                status_code=403,
                detail={"code": "FORBIDDEN", "message": "Keyboard session belongs to another device"},
            )
        stopped = runtime.input_manager.stop_keyboard(keyboard_id, reason="Stopped by Android device")
        assert stopped is not None
        return ControlSessionResponse(
            protocol_version=PROTOCOL_VERSION,
            control_id=stopped.control_id,
            status=stopped.status,
            device_id=stopped.device_id,
            device_name=stopped.device_name,
        )

    @app.exception_handler(TerminalSecurityError)
    async def terminal_security_error_handler(_: Request, exc: TerminalSecurityError) -> JSONResponse:
        return JSONResponse(
            status_code=403,
            content={"error": {"code": "TERMINAL_POLICY_DENIED", "message": str(exc)}},
        )

    @app.get("/api/v1/terminal/directories")
    async def list_terminal_directories(
        _: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        dirs = runtime.terminal_manager.list_approved_directories()
        return {
            "protocol_version": PROTOCOL_VERSION,
            "directories": [d.model_dump() for d in dirs],
        }

    @app.get("/api/v1/terminal/sessions")
    async def list_terminal_sessions(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        sessions = runtime.terminal_manager.list_sessions(device_id=device.id)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "sessions": [s.model_dump() for s in sessions],
        }

    @app.post("/api/v1/terminal/sessions")
    async def create_terminal_session(
        body: CreateTerminalSessionRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        sess = runtime.terminal_manager.create_session(
            device_id=device.id,
            directory_id=body.directory_id,
        )
        return {
            "protocol_version": PROTOCOL_VERSION,
            "session": sess.model_dump(),
        }

    @app.get("/api/v1/terminal/sessions/{session_id}")
    async def get_terminal_session(
        session_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            sess = runtime.terminal_manager.get_session(session_id, device_id=device.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": str(exc)}) from exc
        cmds = runtime.terminal_manager.list_commands(session_id=session_id, device_id=device.id)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "session": sess.model_dump(),
            "commands": [c.model_dump() for c in cmds],
        }

    @app.post("/api/v1/terminal/sessions/{session_id}/commands")
    async def submit_terminal_command(
        session_id: str,
        body: SubmitCommandRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            cmd = runtime.terminal_manager.submit_command(
                session_id=session_id,
                device_id=device.id,
                command_text=body.command,
                client_request_id=body.client_request_id,
                timeout_seconds=body.timeout_seconds,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": str(exc)}) from exc
        return {
            "protocol_version": PROTOCOL_VERSION,
            "command": cmd.model_dump(),
        }

    @app.get("/api/v1/terminal/commands/{command_id}")
    async def get_terminal_command(
        command_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            cmd = runtime.terminal_manager.get_command(command_id, device_id=device.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": str(exc)}) from exc
        return {
            "protocol_version": PROTOCOL_VERSION,
            "command": cmd.model_dump(),
        }

    @app.post("/api/v1/terminal/commands/{command_id}/stop")
    async def stop_terminal_command(
        command_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            cmd = await runtime.terminal_manager.stop_command(command_id, device_id=device.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": str(exc)}) from exc
        return {
            "protocol_version": PROTOCOL_VERSION,
            "command": cmd.model_dump(),
        }

    @app.post("/api/v1/terminal/sessions/{session_id}/close")
    async def close_terminal_session(
        session_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            sess = await runtime.terminal_manager.close_session(session_id, device_id=device.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": str(exc)}) from exc
        return {
            "protocol_version": PROTOCOL_VERSION,
            "session": sess.model_dump(),
        }

    @app.get("/api/v1/antigravity/status")
    async def get_antigravity_status(
        _: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        return {
            "protocol_version": PROTOCOL_VERSION,
            "status": runtime.antigravity_manager.get_status().model_dump(),
        }

    @app.get("/api/v1/antigravity/projects")
    async def list_antigravity_projects(
        _: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        projects = runtime.antigravity_manager.list_projects()
        return {
            "protocol_version": PROTOCOL_VERSION,
            "projects": [p.model_dump() for p in projects],
        }

    @app.post("/api/v1/antigravity/projects/{project_id}/open")
    async def open_antigravity_project(
        project_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        status = runtime.antigravity_manager.launch_project(project_id, device_id=device.id)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "status": status.model_dump(),
        }

    @app.post("/api/v1/antigravity/launch")
    async def launch_antigravity(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        status = runtime.antigravity_manager.launch_project(None, device_id=device.id)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "status": status.model_dump(),
        }

    @app.post("/api/v1/antigravity/tasks")
    async def submit_antigravity_task(
        body: SubmitAntigravityTaskRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        task = runtime.antigravity_manager.submit_task(
            device_id=device.id,
            project_id=body.project_id,
            prompt_text=body.prompt,
            client_request_id=body.client_request_id,
        )
        return {
            "protocol_version": PROTOCOL_VERSION,
            "task": task.model_dump(),
        }

    @app.get("/api/v1/antigravity/tasks")
    async def list_antigravity_tasks(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        tasks = runtime.antigravity_manager.list_tasks(device_id=device.id)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "tasks": [t.model_dump() for t in tasks],
        }

    @app.get("/api/v1/antigravity/tasks/{task_id}")
    async def get_antigravity_task(
        task_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            task = runtime.antigravity_manager.get_task(task_id, device_id=device.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": str(exc)}) from exc
        return {
            "protocol_version": PROTOCOL_VERSION,
            "task": task.model_dump(),
        }

    @app.post("/api/v1/antigravity/tasks/{task_id}/cancel")
    async def cancel_antigravity_task(
        task_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            task = await runtime.antigravity_manager.cancel_task(task_id, device_id=device.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": str(exc)}) from exc
        return {
            "protocol_version": PROTOCOL_VERSION,
            "task": task.model_dump(),
        }

    @app.post("/api/v1/antigravity/tasks/{task_id}/reorder")
    async def reorder_antigravity_task(
        task_id: str,
        body: ReorderTaskRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            queue = await runtime.antigravity_manager.reorder_task(
                task_id,
                body.new_position,
                device_id=device.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": str(exc)}) from exc
        return {
            "protocol_version": PROTOCOL_VERSION,
            "queue": queue.model_dump(),
        }

    @app.get("/api/v1/antigravity/queue")
    async def get_antigravity_queue(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        queue = runtime.antigravity_manager.get_queue(device_id=device.id)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "queue": queue.model_dump(),
        }

    @app.post("/api/v1/antigravity/queue/pause")
    async def pause_antigravity_queue(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        queue = await runtime.antigravity_manager.pause_queue(device_id=device.id)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "queue": queue.model_dump(),
        }

    @app.post("/api/v1/antigravity/queue/resume")
    async def resume_antigravity_queue(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        queue = await runtime.antigravity_manager.resume_queue(device_id=device.id)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "queue": queue.model_dump(),
        }

    @app.exception_handler(MediaUnsupportedError)
    async def media_unsupported_error_handler(_: Request, exc: MediaUnsupportedError) -> JSONResponse:
        return JSONResponse(
            status_code=501,
            content={"error": {"code": "NOT_IMPLEMENTED", "message": str(exc)}},
        )

    @app.exception_handler(MediaStorageError)
    async def media_storage_error_handler(_: Request, exc: MediaStorageError) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "MEDIA_ERROR", "message": str(exc)}},
        )

    @app.post("/api/v1/media/screenshot")
    async def capture_screenshot_endpoint(
        body: ScreenshotRequest = ScreenshotRequest(),
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        item = runtime.media_service.capture_screenshot(
            device_id=device.id,
            fmt=body.format,
            quality=body.quality,
        )
        return {
            "protocol_version": PROTOCOL_VERSION,
            "item": item.model_dump(),
        }

    @app.post("/api/v1/media/recording/request")
    async def request_recording_endpoint(
        body: RecordingRequest = RecordingRequest(),
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        st = runtime.media_service.request_recording(
            device_id=device.id,
            device_name=device.device_name,
            fps=body.fps,
            max_width=body.max_width,
            max_height=body.max_height,
        )
        return {
            "protocol_version": PROTOCOL_VERSION,
            "status": st.model_dump(),
        }

    @app.post("/api/v1/media/recording/start")
    async def start_recording_endpoint(
        body: RecordingStartRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            st = runtime.media_service.start_recording(body.recording_id, device_id=device.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": str(exc)}) from exc
        return {
            "protocol_version": PROTOCOL_VERSION,
            "status": st.model_dump(),
        }

    @app.post("/api/v1/media/recording/stop")
    async def stop_recording_endpoint(
        body: RecordingStopRequest = RecordingStopRequest(),
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            st = runtime.media_service.stop_recording(body.recording_id, device_id=device.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": str(exc)}) from exc
        return {
            "protocol_version": PROTOCOL_VERSION,
            "status": st.model_dump(),
        }

    @app.get("/api/v1/media/recording/status")
    async def recording_status_endpoint(
        _: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        return {
            "protocol_version": PROTOCOL_VERSION,
            "status": runtime.media_service.get_recording_status().model_dump(),
            "storage": runtime.media_service.storage_usage().model_dump(),
        }

    @app.get("/api/v1/media/list")
    async def list_media_endpoint(
        media_type: Optional[str] = None,
        _: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        items = runtime.media_service.list_media(media_type=media_type)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "items": [i.model_dump() for i in items],
            "storage": runtime.media_service.storage_usage().model_dump(),
        }

    @app.get("/api/v1/media/{media_id}")
    async def get_media_metadata_endpoint(
        media_id: str,
        _: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            item = runtime.media_service.get_media_item(media_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
        return {
            "protocol_version": PROTOCOL_VERSION,
            "item": item.model_dump(),
        }

    @app.get("/api/v1/media/{media_id}/download")
    async def download_media_endpoint(
        media_id: str,
        request: Request,
        _: DeviceRecord = Depends(require_authenticated_device),
    ) -> StreamingResponse:
        try:
            item, file_path = runtime.media_service.get_media_file(media_id)
        except (KeyError, FileNotFoundError) as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc

        total_size = file_path.stat().st_size
        range_header = request.headers.get("range")
        start = 0
        end = total_size - 1
        status_code = 200

        if range_header and range_header.startswith("bytes="):
            spec = range_header[6:].split(",")[0].strip()
            parts = spec.split("-", 1)
            try:
                if parts[0]:
                    start = int(parts[0])
                    end = int(parts[1]) if parts[1] else total_size - 1
                elif parts[1]:
                    suffix = int(parts[1])
                    start = max(0, total_size - suffix)
                    end = total_size - 1
                if start < 0 or start >= total_size or end < start:
                    raise HTTPException(status_code=416, detail="Requested Range Not Satisfiable")
                end = min(end, total_size - 1)
                status_code = 206
            except ValueError as exc:
                raise HTTPException(status_code=416, detail="Invalid Range header") from exc

        content_length = (end - start) + 1

        def _iter_chunks():
            chunk_size = 65536
            with file_path.open("rb") as f:
                f.seek(start)
                remaining = content_length
                while remaining > 0:
                    data = f.read(min(chunk_size, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Content-Disposition": f'inline; filename="{item.filename}"',
        }
        if status_code == 206:
            headers["Content-Range"] = f"bytes {start}-{end}/{total_size}"

        return StreamingResponse(
            _iter_chunks(),
            status_code=status_code,
            media_type=item.mime_type,
            headers=headers,
        )

    @app.post("/api/v1/media/{media_id}/delete")
    async def delete_media_endpoint(
        media_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            runtime.media_service.delete_media(media_id, device_id=device.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
        return {
            "protocol_version": PROTOCOL_VERSION,
            "deleted": True,
            "media_id": media_id,
        }

    @app.websocket("/ws/v1/media")
    async def websocket_media_endpoint(websocket: WebSocket) -> None:
        await runtime.media_service.handle_media_websocket(websocket)

    @app.websocket("/ws/v1/antigravity")
    async def websocket_antigravity_endpoint(websocket: WebSocket) -> None:
        await runtime.antigravity_manager.handle_antigravity_websocket(websocket)

    @app.websocket("/ws/v1/terminal")
    async def websocket_terminal_endpoint(websocket: WebSocket) -> None:
        await runtime.terminal_manager.handle_terminal_websocket(websocket)

    @app.websocket("/ws/v1/input")
    async def websocket_input_endpoint(websocket: WebSocket) -> None:
        await runtime.input_manager.handle_input_websocket(websocket)

    @app.websocket("/ws/v1")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await runtime.ws_manager.handle_connection(websocket)

    # ------------------------------------------------------------------
    # Phase 7: File Manager & Laptop System Controls
    # ------------------------------------------------------------------

    @app.get("/api/v1/files/roots")
    async def list_file_roots(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        roots = runtime.file_service.list_approved_directories()
        return {
            "protocol_version": PROTOCOL_VERSION,
            "roots": [r.model_dump() for r in roots],
        }

    @app.get("/api/v1/files/list")
    async def list_files_endpoint(
        root_id: str,
        rel_path: str = "",
        sort_by: str = "name",
        descending: bool = False,
        include_hidden: bool = False,
        limit: int = 500,
        offset: int = 0,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        if sort_by not in ("name", "size", "modified", "type"):
            raise HTTPException(status_code=400, detail={"code": "INVALID_SORT", "message": "Invalid sort_by"})
        try:
            res = runtime.file_service.list_directory(
                device.id,
                root_id,
                rel_path,
                sort_by=sort_by,  # type: ignore[arg-type]
                descending=descending,
                include_hidden=include_hidden,
                limit=limit,
                offset=offset,
            )
            return {"protocol_version": PROTOCOL_VERSION, **res.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=403, detail={"code": "FILE_ACCESS_DENIED", "message": str(exc)}) from exc

    @app.get("/api/v1/files/metadata")
    async def file_metadata_endpoint(
        root_id: str,
        rel_path: str = "",
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            res = runtime.file_service.get_metadata(device.id, root_id, rel_path)
            return {"protocol_version": PROTOCOL_VERSION, **res.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=403, detail={"code": "FILE_ACCESS_DENIED", "message": str(exc)}) from exc

    @app.get("/api/v1/files/search")
    async def search_files_endpoint(
        root_id: str,
        query: str,
        rel_path: str = "",
        max_results: int = 100,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            res = runtime.file_service.search(device.id, root_id, query, rel_path, max_results=max_results)
            return {"protocol_version": PROTOCOL_VERSION, **res.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=403, detail={"code": "FILE_ACCESS_DENIED", "message": str(exc)}) from exc

    @app.post("/api/v1/files/folder")
    async def create_folder_endpoint(
        body: CreateFolderRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            res = runtime.file_service.create_folder(
                device.id, body.root_id, body.parent_rel_path, body.folder_name
            )
            return {"protocol_version": PROTOCOL_VERSION, **res.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=400, detail={"code": "FILE_OP_FAILED", "message": str(exc)}) from exc

    @app.post("/api/v1/files/rename")
    async def rename_file_endpoint(
        body: RenameItemRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            res = runtime.file_service.rename_item(device.id, body.root_id, body.rel_path, body.new_name)
            return {"protocol_version": PROTOCOL_VERSION, **res.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=400, detail={"code": "FILE_OP_FAILED", "message": str(exc)}) from exc

    @app.post("/api/v1/files/copy")
    async def copy_file_endpoint(
        body: CopyMoveRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            res = runtime.file_service.copy_or_move(
                device.id,
                "copy",
                body.source_root_id,
                body.source_rel_path,
                body.dest_root_id,
                body.dest_parent_rel_path,
                overwrite=body.overwrite,
            )
            return {"protocol_version": PROTOCOL_VERSION, **res.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=400, detail={"code": "FILE_OP_FAILED", "message": str(exc)}) from exc

    @app.post("/api/v1/files/move")
    async def move_file_endpoint(
        body: CopyMoveRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            res = runtime.file_service.copy_or_move(
                device.id,
                "move",
                body.source_root_id,
                body.source_rel_path,
                body.dest_root_id,
                body.dest_parent_rel_path,
                overwrite=body.overwrite,
            )
            return {"protocol_version": PROTOCOL_VERSION, **res.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=400, detail={"code": "FILE_OP_FAILED", "message": str(exc)}) from exc

    @app.post("/api/v1/files/delete")
    async def delete_file_endpoint(
        body: DeleteItemRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            res = runtime.file_service.delete_item(device.id, body.root_id, body.rel_path, confirm=body.confirm)
            return {"protocol_version": PROTOCOL_VERSION, **res.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=400, detail={"code": "FILE_OP_FAILED", "message": str(exc)}) from exc

    @app.post("/api/v1/files/download/init")
    async def init_download_endpoint(
        body: DownloadInitRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            session, _ = runtime.file_service.init_download(device.id, body.root_id, body.rel_path)
            return {"protocol_version": PROTOCOL_VERSION, "transfer": session.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=403, detail={"code": "DOWNLOAD_DENIED", "message": str(exc)}) from exc

    @app.get("/api/v1/files/download/{transfer_id}")
    async def download_file_stream(
        transfer_id: str,
        request: Request,
        device: DeviceRecord = Depends(require_authenticated_device),
    ):
        try:
            session, file_path = runtime.file_service.resolve_download_file(transfer_id, device.id)
        except FileSecurityError as exc:
            raise HTTPException(status_code=404, detail={"code": "DOWNLOAD_NOT_FOUND", "message": str(exc)}) from exc

        total_size = int(file_path.stat().st_size)
        range_header = request.headers.get("range")
        start = 0
        end = max(0, total_size - 1)
        status_code = 200

        if range_header and range_header.startswith("bytes=") and total_size > 0:
            spec = range_header[6:].split(",")[0].strip()
            parts = spec.split("-", 1)
            try:
                if parts[0]:
                    start = int(parts[0])
                    end = int(parts[1]) if parts[1] else total_size - 1
                elif parts[1]:
                    suffix = int(parts[1])
                    start = max(0, total_size - suffix)
                    end = total_size - 1
                if start < 0 or start >= total_size or end < start:
                    raise HTTPException(status_code=416, detail="Requested Range Not Satisfiable")
                end = min(end, total_size - 1)
                status_code = 206
            except ValueError as exc:
                raise HTTPException(status_code=416, detail="Invalid Range header") from exc

        content_length = (end - start) + 1 if total_size > 0 else 0

        def _iter_chunks():
            chunk_size = 65536
            sent = start
            with file_path.open("rb") as f:
                f.seek(start)
                remaining = content_length
                while remaining > 0:
                    if runtime.file_service.transfers.is_cancelled(transfer_id):
                        break
                    data = f.read(min(chunk_size, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    sent += len(data)
                    yield data
            if not runtime.file_service.transfers.is_cancelled(transfer_id):
                runtime.file_service.transfers.update_download_progress(
                    transfer_id, sent, completed=(sent >= total_size)
                )

        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Content-Disposition": f'attachment; filename="{session.file_name}"',
            "X-File-Sha256": session.sha256,
        }
        if status_code == 206 and total_size > 0:
            headers["Content-Range"] = f"bytes {start}-{end}/{total_size}"

        return StreamingResponse(
            _iter_chunks(),
            status_code=status_code,
            media_type="application/octet-stream",
            headers=headers,
        )

    @app.post("/api/v1/files/upload/init")
    async def init_upload_endpoint(
        body: UploadInitRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            session = runtime.file_service.init_upload(
                device.id,
                body.root_id,
                body.parent_rel_path,
                body.file_name,
                body.total_bytes,
                sha256=body.sha256,
                overwrite=body.overwrite,
            )
            return {"protocol_version": PROTOCOL_VERSION, "transfer": session.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=400, detail={"code": "UPLOAD_INIT_FAILED", "message": str(exc)}) from exc

    @app.put("/api/v1/files/upload/{transfer_id}/chunk")
    async def upload_chunk_endpoint(
        transfer_id: str,
        request: Request,
        offset: int = 0,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        data = await request.body()
        try:
            session = runtime.file_service.transfers.write_upload_chunk(transfer_id, device.id, offset, data)
            return {"protocol_version": PROTOCOL_VERSION, "transfer": session.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=400, detail={"code": "UPLOAD_CHUNK_FAILED", "message": str(exc)}) from exc

    @app.post("/api/v1/files/upload/{transfer_id}/complete")
    async def complete_upload_endpoint(
        transfer_id: str,
        overwrite: bool = False,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            session = runtime.file_service.complete_upload(transfer_id, device.id, overwrite=overwrite)
            return {"protocol_version": PROTOCOL_VERSION, "transfer": session.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=400, detail={"code": "UPLOAD_COMPLETE_FAILED", "message": str(exc)}) from exc

    @app.get("/api/v1/files/transfers")
    async def list_transfers_endpoint(
        limit: int = 50,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        transfers = runtime.file_service.transfers.list_transfers(limit=limit)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "transfers": [t.model_dump() for t in transfers],
        }

    @app.post("/api/v1/files/transfers/{transfer_id}/cancel")
    async def cancel_transfer_endpoint(
        transfer_id: str,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            session = runtime.file_service.transfers.cancel_transfer(transfer_id, device_id=device.id)
            if session is None:
                raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Transfer not found"})
            return {"protocol_version": PROTOCOL_VERSION, "transfer": session.model_dump()}
        except FileSecurityError as exc:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": str(exc)}) from exc

    @app.get("/api/v1/system/info")
    async def system_overview_endpoint(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        overview = runtime.system_service.get_overview()
        return {"protocol_version": PROTOCOL_VERSION, **overview.model_dump()}

    @app.get("/api/v1/system/storage")
    async def system_storage_endpoint(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        storage = runtime.system_service.get_storage()
        return {"protocol_version": PROTOCOL_VERSION, **storage.model_dump()}

    @app.get("/api/v1/system/power")
    async def system_power_endpoint(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        power = runtime.system_service.get_power()
        return {"protocol_version": PROTOCOL_VERSION, **power.model_dump()}

    @app.get("/api/v1/system/volume")
    async def system_get_volume_endpoint(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        volume = runtime.system_service.get_volume()
        return {"protocol_version": PROTOCOL_VERSION, **volume.model_dump()}

    @app.post("/api/v1/system/volume")
    async def system_set_volume_endpoint(
        body: SetVolumeRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            volume = runtime.system_service.update_volume(
                device.id,
                volume_percent=body.volume_percent,
                delta=body.delta,
                is_muted=body.is_muted,
            )
            return {"protocol_version": PROTOCOL_VERSION, **volume.model_dump()}
        except UnsupportedPlatformError as exc:
            raise HTTPException(status_code=501, detail={"code": "NOT_IMPLEMENTED", "message": str(exc)}) from exc
        except VolumeError as exc:
            raise HTTPException(status_code=503, detail={"code": "VOLUME_UNAVAILABLE", "message": str(exc)}) from exc

    @app.post("/api/v1/system/media")
    async def system_media_control_endpoint(
        body: MediaControlRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            res = runtime.system_service.send_media_action(device.id, body.action)
            return {"protocol_version": PROTOCOL_VERSION, **res.model_dump()}
        except UnsupportedPlatformError as exc:
            raise HTTPException(status_code=501, detail={"code": "NOT_IMPLEMENTED", "message": str(exc)}) from exc
        except VolumeError as exc:
            raise HTTPException(status_code=400, detail={"code": "MEDIA_ACTION_FAILED", "message": str(exc)}) from exc

    # ------------------------------------------------------------------
    # Phase 8C: Hybrid Synchronization Endpoints (/api/v1/sync/*)
    # ------------------------------------------------------------------

    @app.get("/api/v1/sync/status")
    async def sync_status_endpoint(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        status = runtime.sync_engine.get_status(database_backend=runtime.config.db_backend)
        return {"protocol_version": PROTOCOL_VERSION, **status.model_dump()}

    @app.post("/api/v1/sync/push")
    async def sync_push_endpoint(
        body: SyncPushRequest,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            res = runtime.sync_engine.push_items_to_cloud(body.items)
            return {"protocol_version": PROTOCOL_VERSION, **res.model_dump()}
        except SyncPolicyError as exc:
            raise HTTPException(status_code=403, detail={"code": "SYNC_POLICY_DENIED", "message": str(exc)}) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail={"code": "CLOUD_UNAVAILABLE", "message": str(exc)}) from exc

    @app.get("/api/v1/sync/pull/{entity_type}")
    async def sync_pull_endpoint(
        entity_type: str,
        since: str = "",
        limit: int = 100,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        try:
            res = runtime.sync_engine.pull_from_cloud(entity_type, since=since, limit=limit)
            return {"protocol_version": PROTOCOL_VERSION, **res.model_dump()}
        except SyncPolicyError as exc:
            raise HTTPException(status_code=403, detail={"code": "SYNC_POLICY_DENIED", "message": str(exc)}) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail={"code": "CLOUD_UNAVAILABLE", "message": str(exc)}) from exc

    @app.get("/api/v1/sync/checkpoints")
    async def sync_checkpoints_endpoint(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        status = runtime.sync_engine.get_status(database_backend=runtime.config.db_backend)
        return {"protocol_version": PROTOCOL_VERSION, "checkpoints": status.checkpoints}

    @app.get("/api/v1/sync/conflicts")
    async def sync_conflicts_endpoint(
        limit: int = 50,
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        conflicts = runtime.sync_engine.list_conflicts(limit=limit)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "conflicts": [c.model_dump() for c in conflicts],
        }

    @app.post("/api/v1/sync/retry")
    async def sync_retry_endpoint(
        device: DeviceRecord = Depends(require_authenticated_device),
    ) -> dict:
        requeued = runtime.sync_engine.retry_failed()
        outcome = runtime.sync_engine.sync_once()
        status = runtime.sync_engine.get_status(database_backend=runtime.config.db_backend)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "requeued": requeued,
            "sync_result": outcome,
            "status": status.model_dump(),
        }

    return app
