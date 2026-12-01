"""
FastAPI application factory.

Enterprise structure:
- Lifespan: DB init, WebSocket manager, MQTT service, device offline monitor
- Middleware: CORS, Request-ID
- Exception handlers: HTTPException, generic 500
- Routers: v1 REST (auth, users, devices) + WebSocket
"""

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text, update

from app.api.v1.api import api_router
from app.api import websocket as ws_router
from app.core.config import get_settings
from app.core.database import SessionLocal, engine
from app.core.security import hash_password
from app.models import Device, DeviceCommand, RefreshTokenSession, User
from app.mqtt import MqttService
from app.schemas.user import UserCreate

logger = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)


class WebSocketManager:
    def __init__(self) -> None:
        self.connections: dict[WebSocket, str] = {}

    async def connect(
        self,
        websocket: WebSocket,
        role: str,
        subprotocol: str | None = None,
    ) -> None:
        await websocket.accept(subprotocol=subprotocol)
        self.connections[websocket] = role

    def disconnect(self, websocket: WebSocket) -> None:
        self.connections.pop(websocket, None)

    async def broadcast(self, event: dict) -> None:
        disconnected: list[WebSocket] = []
        admin_only = event.get("event") == "alert"
        for connection, role in tuple(self.connections.items()):
            if admin_only and role != "admin":
                continue
            try:
                await connection.send_json(event)
            except Exception:
                disconnected.append(connection)
        for connection in disconnected:
            self.disconnect(connection)


def bootstrap_admin() -> None:
    """Create the configured admin, optionally replacing the existing one."""
    settings = get_settings()
    if settings.bootstrap_admin_email and settings.bootstrap_admin_password:
        bootstrap_user = UserCreate(
            email=settings.bootstrap_admin_email,
            password=settings.bootstrap_admin_password,
        )
        with SessionLocal() as db:
            target_user = db.query(User).filter(User.email == bootstrap_user.email).first()
            if target_user:
                if target_user.role != "admin":
                    raise RuntimeError(
                        "BOOTSTRAP_ADMIN_EMAIL already belongs to a non-admin account"
                    )
                return

            existing_admin = db.query(User).filter(User.role == "admin").one_or_none()
            if existing_admin:
                if not settings.bootstrap_admin_replace_existing:
                    logger.warning(
                        "Bootstrap admin was not created because an admin already exists"
                    )
                    return

                existing_admin.role = "user"
                existing_admin.is_active = False
                existing_admin.token_version += 1
                db.flush()
                db.query(RefreshTokenSession).filter(
                    RefreshTokenSession.user_id == existing_admin.id,
                    RefreshTokenSession.revoked_at.is_(None),
                ).update(
                    {RefreshTokenSession.revoked_at: datetime.now(UTC)},
                    synchronize_session=False,
                )

            db.add(
                User(
                    email=str(bootstrap_user.email),
                    password_hash=hash_password(bootstrap_user.password),
                    role="admin",
                    is_active=True,
                )
            )
            db.commit()


def mark_stale_devices_offline(timeout_seconds: int) -> list[dict[str, object]]:
    cutoff = datetime.now(UTC) - timedelta(seconds=timeout_seconds)
    statement = (
        update(Device)
        .where(
            Device.is_online.is_(True),
            Device.last_seen_at.is_not(None),
            Device.last_seen_at < cutoff,
        )
        .values(is_online=False)
        .returning(Device.id, Device.is_online, Device.last_seen_at)
    )
    with SessionLocal() as db:
        devices = [dict(row) for row in db.execute(statement).mappings()]
        db.commit()
    return [
        {
            "device_id": device["id"],
            "is_online": device["is_online"],
            "last_seen_at": device["last_seen_at"].isoformat(),
        }
        for device in devices
    ]


def mark_stale_commands_timed_out(timeout_seconds: int) -> list[dict[str, object]]:
    now = datetime.now(UTC)
    cutoff = now - timedelta(seconds=timeout_seconds)
    statement = (
        update(DeviceCommand)
        .where(
            DeviceCommand.status == "accepted",
            DeviceCommand.created_at < cutoff,
        )
        .values(
            status="timed_out",
            error="No hardware confirmation before the command deadline",
            completed_at=now,
        )
        .returning(DeviceCommand.id, DeviceCommand.device_id, DeviceCommand.status)
    )
    with SessionLocal() as db:
        commands = [dict(row) for row in db.execute(statement).mappings()]
        db.commit()
    return commands


async def monitor_device_status(app: FastAPI) -> None:
    settings = get_settings()
    while True:
        try:
            stale_devices = await asyncio.to_thread(
                mark_stale_devices_offline, settings.device_offline_timeout_seconds
            )
            for device in stale_devices:
                await app.state.websocket_manager.broadcast(
                    {"event": "device_status", "data": device}
                )
            timed_out_commands = await asyncio.to_thread(
                mark_stale_commands_timed_out, settings.command_timeout_seconds
            )
            for command in timed_out_commands:
                await app.state.websocket_manager.broadcast(
                    {"event": "command_status", "data": command}
                )
        except Exception:
            logger.exception("Device offline check failed")
        await asyncio.sleep(5)


async def add_request_id(request: Request, call_next):
    """Middleware: add a unique X-Request-ID to every request and response."""
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    bootstrap_admin()
    app.state.websocket_manager = WebSocketManager()
    app.state.mqtt = MqttService(app.state.websocket_manager, asyncio.get_running_loop())
    app.state.mqtt.start()
    status_task = asyncio.create_task(monitor_device_status(app))
    try:
        yield
    finally:
        status_task.cancel()
        try:
            await status_task
        except asyncio.CancelledError:
            pass
        app.state.mqtt.stop()


app = FastAPI(
    title=get_settings().app_name,
    version=get_settings().version,
    debug=get_settings().debug,
    lifespan=lifespan,
)

# --- Middleware ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip() for origin in get_settings().cors_origins.split(",") if origin.strip()
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Accept", "Authorization", "Content-Type", "X-Request-ID"],
)
app.middleware("http")(add_request_id)

# --- Exception handlers ---
@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "request_id": getattr(request.state, "request_id", None)},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error: %s", exc)
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error",
            "request_id": getattr(request.state, "request_id", None),
        },
    )


# --- Routers ---
app.include_router(api_router, prefix="/api/v1")
app.include_router(ws_router.router)


@app.get("/health/live", tags=["operations"])
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["operations"])
def readiness(request: Request) -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc
    if get_settings().mqtt_enabled and not request.app.state.mqtt.connected:
        raise HTTPException(status_code=503, detail="MQTT is unavailable")
    return {"status": "ready"}


@app.get("/health", tags=["operations"], include_in_schema=False)
def health_alias(request: Request) -> dict[str, str]:
    return readiness(request)
