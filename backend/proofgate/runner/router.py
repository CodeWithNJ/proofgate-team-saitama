"""Public session-scoped run routes and resumable SSE."""

import asyncio
from datetime import datetime, timezone
import sqlite3
import time
from uuid import UUID

from fastapi import APIRouter, Header, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..ports import Execution, Mode
from .control import RunControl, RunError

_BASE = "/api/v1/sessions/{session_id}/runs"


class _RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    case_id: str = Field(min_length=1, max_length=128)
    mode: Mode
    execution: Execution
    seed: int = Field(ge=0, le=2147483647)


def _cursor(query: str | None, header: str | None):
    values = [value for value in (query, header) if value is not None]
    if any(not value.isascii() or not value.isdigit() or len(value) > 10 for value in values):
        raise RunError(422, "INVALID_CURSOR", "Event cursor must be a non-negative integer")
    if len(values) == 2 and int(values[0]) != int(values[1]):
        raise RunError(422, "INVALID_CURSOR", "Conflicting event cursors")
    return int(values[0]) if values else 0


def create_router(get_control, authorize, error):
    router = APIRouter()

    def call(func, *args):
        try:
            return func(*args)
        except RunError as exc:
            raise error(exc.status, exc.code, exc.message) from None
        except sqlite3.Error:
            raise error(503, "UNAVAILABLE", "Run storage is temporarily unavailable") from None

    @router.get("/api/v1/cases")
    def cases():
        return RunControl.cases()

    @router.post(_BASE, status_code=202)
    async def create(request: Request, session_id: UUID, authorization: str | None = Header(default=None)):
        sid = str(session_id)
        session = await run_in_threadpool(authorize, request, sid, authorization)
        try:
            data = _RunCreate.model_validate(await request.json())
        except (ValueError, RecursionError, ValidationError):
            raise error(422, "INVALID_REQUEST", "Run creation requires valid replay parameters") from None
        control = get_control(request)
        return await run_in_threadpool(call, control.start, sid, session.domain, data.case_id,
                                        data.mode, data.execution, data.seed)

    @router.get(_BASE + "/{run_id}")
    def get(request: Request, session_id: UUID, run_id: UUID, authorization: str | None = Header(default=None)):
        sid = str(session_id)
        authorize(request, sid, authorization)
        return call(get_control(request).get, sid, str(run_id))

    @router.get(_BASE + "/{run_id}/evidence")
    def evidence(request: Request, session_id: UUID, run_id: UUID, authorization: str | None = Header(default=None)):
        sid = str(session_id)
        authorize(request, sid, authorization)
        return call(get_control(request).evidence, sid, str(run_id))

    @router.get(_BASE + "/{run_id}/events")
    async def events(request: Request, session_id: UUID, run_id: UUID, after: str | None = None,
                     last_event_id: str | None = Header(default=None), authorization: str | None = Header(default=None)):
        sid, rid = str(session_id), str(run_id)
        session = await run_in_threadpool(authorize, request, sid, authorization)
        cursor = call(_cursor, after, last_event_id)
        control = get_control(request)
        batch, terminal = await run_in_threadpool(call, control.events, sid, rid, cursor)

        async def stream():
            nonlocal cursor, batch, terminal
            last_heartbeat = time.monotonic()
            while datetime.now(timezone.utc) < session.expires_at:
                for seq, event in batch:
                    if datetime.now(timezone.utc) >= session.expires_at:
                        return
                    yield f"id: {seq}\nevent: proofgate\ndata: {event}\n\n"
                    cursor = seq
                if terminal:
                    return
                if time.monotonic() - last_heartbeat >= 10:
                    yield ": heartbeat\n\n"
                    last_heartbeat = time.monotonic()
                await asyncio.sleep(0.15)
                try:
                    batch, terminal = await run_in_threadpool(control.events, sid, rid, cursor)
                except (RunError, sqlite3.Error):
                    return

        return StreamingResponse(stream(), media_type="text/event-stream", headers={
            "Cache-Control": "no-store", "X-Accel-Buffering": "no",
        })

    return router
