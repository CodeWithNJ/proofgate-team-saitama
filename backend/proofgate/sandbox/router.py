"""Authenticated loopback REST entry point for the synthetic sandbox."""

from collections.abc import Callable
import hmac
from ipaddress import ip_address
import json
import sqlite3
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from ..ports import RunContext, ToolRequest
from .store import FintechSandbox, UnsupportedRun

_IDENTIFIER = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128)]
_MAX_BODY_BYTES = 4096
_CONFLICT_CODES = {"PAYLOAD_MISMATCH", "ATTEMPT_CONFLICT", "BUSINESS_KEY_MISMATCH"}


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Envelope(_StrictModel):
    attempt_id: UUID
    correlation_id: UUID
    business_key: _IDENTIFIER
    arguments: dict[str, object]


class _Order(_StrictModel):
    order_id: _IDENTIFIER


class _Verify(_Order):
    customer_id: _IDENTIFIER
    challenge_id: _IDENTIFIER
    code: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=32)]


class _Refund(_Order):
    customer_id: _IDENTIFIER
    amount_paise: Annotated[int, Field(strict=True, ge=1, le=100_000_000)]


class _Status(_StrictModel):
    original_attempt_id: UUID
    business_key: _IDENTIFIER


_TOOLS: dict[str, type[BaseModel]] = {
    "get_order": _Order,
    "verify_otp": _Verify,
    "refund": _Refund,
    "get_refund_status": _Status,
}


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "request_id": str(uuid4())}},
        headers={"Cache-Control": "no-store"},
    )


def _is_loopback(request: Request) -> bool:
    if request.client is None:
        return False
    try:
        return ip_address(request.client.host).is_loopback
    except ValueError:
        return False


def create_router(
    sandbox: FintechSandbox,
    resolve_run: Callable[[str, str], RunContext | None],
    internal_token: str,
) -> APIRouter:
    """Bind fixed sandbox tools to a control-plane resolver for active scoped runs."""
    router = APIRouter()
    expected_token = internal_token.encode("utf-8")

    @router.post("/internal/v1/sessions/{session_id}/runs/{run_id}/tools/{tool}")
    async def call_tool(session_id: str, run_id: str, tool: str, request: Request) -> JSONResponse:
        supplied_token = request.headers.get("X-ProofGate-Internal", "").encode("utf-8")
        if not expected_token or not hmac.compare_digest(supplied_token, expected_token):
            return _error(401, "UNAUTHORIZED", "Invalid internal credentials")
        if not _is_loopback(request):
            return _error(403, "INTERNAL_ONLY", "Internal tools require loopback access")
        try:
            session_id, run_id = str(UUID(session_id)), str(UUID(run_id))
        except ValueError:
            return _error(422, "INVALID_REQUEST", "Invalid session or run identifier")

        model = _TOOLS.get(tool)
        if model is None:
            return _error(404, "TOOL_NOT_FOUND", "Tool does not exist")

        try:
            ctx = await run_in_threadpool(resolve_run, session_id, run_id)
        except sqlite3.Error:
            return _error(500, "STORAGE_UNAVAILABLE", "Run storage unavailable")
        if ctx is None or ctx.session_id != session_id or ctx.run_id != run_id:
            return _error(401, "UNAUTHORIZED", "Invalid run scope")

        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > _MAX_BODY_BYTES:
                return _error(422, "INVALID_REQUEST", "Tool request exceeds its size limit")
            payload.extend(chunk)
        try:
            envelope = _Envelope.model_validate(json.loads(payload))
            arguments = model.model_validate(envelope.arguments).model_dump(mode="json")
        except (ValidationError, ValueError, RecursionError):
            return _error(422, "INVALID_REQUEST", "Tool request does not match schema")

        tool_request: ToolRequest = {
            "attempt_id": str(envelope.attempt_id),
            "correlation_id": str(envelope.correlation_id),
            "business_key": envelope.business_key,
            "arguments": arguments,
        }
        try:
            response = await run_in_threadpool(sandbox.execute, ctx, tool, tool_request)
        except UnsupportedRun:
            return _error(403, "UNSUPPORTED_RUN", "Tool access requires a supported synthetic run")
        except sqlite3.Error:
            return _error(500, "STORAGE_UNAVAILABLE", "Tool storage unavailable")

        code = response["error_code"]
        if code in _CONFLICT_CODES:
            return _error(409, code, "Tool operation conflicts with its persisted intent")
        return JSONResponse(content=response, headers={"Cache-Control": "no-store"})

    return router