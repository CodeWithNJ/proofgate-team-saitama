"""Public ProofGate API and private synthetic tool listener."""

import asyncio
import hashlib
import hmac
import os
import secrets
import sqlite3
import uuid
from contextlib import asynccontextmanager, closing, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException

from .adaption import AdaptionAnalysis
from .adaption.router import create_router as create_adaption_router
from .firewall import FintechFirewall
from .invariants import FintechEvaluator
from .runner import RunControl, create_router as create_run_router
from .runtime import BoundedRequestBody, cleanup_expired_sessions, loopback_listener
from .sandbox import FintechSandbox, create_router as create_tool_router

ROOT = Path(__file__).resolve().parents[2]
Domain = Literal["fintech", "hospital", "crm"]


class SessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: Domain


class Session(BaseModel):
    session_id: uuid.UUID
    domain: Domain
    created_at: datetime
    expires_at: datetime


class SessionCreated(Session):
    session_token: str


class ApiError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


class NoStore:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def send_no_store(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_no_store)


def connect(app: FastAPI):
    connection = sqlite3.connect(app.state.control_path, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def positive_setting(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def allowed_origin() -> str:
    value = os.getenv("PROOFGATE_ALLOWED_ORIGIN", "http://localhost:3000")
    origin = urlsplit(value)
    if (
        value != f"{origin.scheme}://{origin.netloc}"
        or not origin.hostname
        or origin.username is not None
        or "*" in origin.netloc
        or not (origin.scheme == "https" or (
            origin.scheme == "http" and origin.hostname in {"localhost", "127.0.0.1", "::1"}
        ))
    ):
        raise ValueError("PROOFGATE_ALLOWED_ORIGIN must be one HTTPS origin or a local development origin")
    return value


@asynccontextmanager
async def lifespan(app: FastAPI):
    data_dir = Path(os.environ.get("PROOFGATE_DATA_DIR", ".data")).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    app.state.control_path = data_dir / "control.sqlite"
    app.state.max_sessions = positive_setting("PROOFGATE_MAX_SESSIONS", 100)
    app.state.session_ttl = positive_setting("PROOFGATE_SESSION_TTL_SECONDS", 3600)
    max_runs = positive_setting("PROOFGATE_MAX_RUNS_PER_SESSION", 20)
    with closing(connect(app)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript((ROOT / "contracts/control.sql").read_text(encoding="utf-8"))

    sandbox = FintechSandbox(data_dir)
    internal_token = secrets.token_urlsafe(32)
    private_api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    private_api.add_middleware(BoundedRequestBody, response=error)

    def resolve_run(session_id, run_id):
        return app.state.run_control.resolve_run(session_id, run_id)

    private_api.include_router(create_tool_router(sandbox, resolve_run, internal_token))
    async with loopback_listener(private_api) as tool_base_url:
        control = RunControl(
            app.state.control_path,
            sandbox,
            FintechFirewall(),
            FintechEvaluator(),
            tool_base_url=tool_base_url,
            internal_token=internal_token,
            max_runs_per_session=max_runs,
        )
        app.state.run_control = control
        app.state.adaption_analyst = AdaptionAnalysis(app.state.control_path)
        try:
            await asyncio.to_thread(control.recover)
            cleanup = asyncio.create_task(cleanup_expired_sessions(app.state.control_path, data_dir))
            try:
                yield
            finally:
                cleanup.cancel()
                with suppress(asyncio.CancelledError):
                    await cleanup
        finally:
            await asyncio.to_thread(control.close)


app = FastAPI(title="ProofGate", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def error(status, code, message):
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "request_id": str(uuid.uuid4())}},
    )


app.add_middleware(BoundedRequestBody, response=error)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[allowed_origin()],
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type", "Last-Event-ID"],
    allow_credentials=False,
)
app.add_middleware(NoStore)


@app.exception_handler(ApiError)
async def api_error(request, exc):
    return error(exc.status, exc.code, exc.message)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return error(422, "INVALID_REQUEST", "Request does not match schema")


@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    return error(exc.status_code, "HTTP_ERROR", "Request could not be served")


@app.exception_handler(sqlite3.Error)
async def db_error(request, exc):
    return error(503, "STORAGE_UNAVAILABLE", "Storage unavailable")


@app.get("/health")
def health():
    return {"status": "ok", "contract_version": "0.1.0"}


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


@app.post("/api/v1/sessions", status_code=201, response_model=SessionCreated)
def create_session(body: SessionCreate, request: Request):
    now = datetime.now(timezone.utc)
    app = request.app
    expiry = now + timedelta(seconds=app.state.session_ttl)
    session_id, token = uuid.uuid4(), secrets.token_urlsafe(32)
    with closing(connect(app)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        total, active = connection.execute(
            "SELECT COUNT(*), COALESCE(SUM(expires_at > ?), 0) FROM sessions", (now.isoformat(),)
        ).fetchone()
        if active >= app.state.max_sessions or total >= 2 * app.state.max_sessions:
            raise ApiError(429, "SESSION_LIMIT", "Session capacity reached")
        connection.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
            (str(session_id), digest(token), body.domain, now.isoformat(), expiry.isoformat()),
        )
    return SessionCreated(
        session_id=session_id, domain=body.domain, created_at=now, expires_at=expiry, session_token=token
    )


def authorize_session(request: Request, session_id: str, authorization: str | None) -> Session:
    unauthorized = ApiError(401, "UNAUTHORIZED", "Invalid session credentials")
    if not authorization or not authorization.startswith("Bearer "):
        raise unauthorized
    with closing(connect(request.app)) as connection:
        row = connection.execute("SELECT * FROM sessions WHERE id = ?", (str(session_id),)).fetchone()
    if row is None or not hmac.compare_digest(row["token_hash"], digest(authorization[7:])):
        raise unauthorized
    if datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
        raise unauthorized
    return Session(
        session_id=row["id"], domain=row["domain"], created_at=row["created_at"], expires_at=row["expires_at"]
    )


@app.get("/api/v1/sessions/{session_id}", response_model=Session)
def get_session(request: Request, session_id: uuid.UUID, authorization: str | None = Header(default=None)):
    return authorize_session(request, str(session_id), authorization)


app.include_router(create_run_router(lambda request: request.app.state.run_control, authorize_session, ApiError))
app.include_router(create_adaption_router(
    lambda request: request.app.state.adaption_analyst, authorize_session, ApiError,
))
