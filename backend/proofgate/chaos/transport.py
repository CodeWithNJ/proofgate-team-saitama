"""HTTP transport for the fixed synthetic sandbox listener."""

from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from ..ports import JSON, Outcome, RunContext, ToolRequest, ToolResponse

TOOLS = frozenset(("refund", "verify_otp", "get_order", "get_refund_status"))


class _Reply(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    attempt_id: str
    business_key: str
    outcome: Outcome
    result: JSON
    error_code: str | None
    effect_id: str | None


def unknown(request: ToolRequest) -> ToolResponse:
    return {
        "attempt_id": request["attempt_id"],
        "business_key": request["business_key"],
        "outcome": "UNKNOWN",
        "result": {},
        "error_code": None,
        "effect_id": None,
    }


class LoopbackTransport:
    def __init__(self, base_url: str, internal_token: str):
        url = urlsplit(base_url)
        if (
            url.scheme != "http"
            or not url.port
            or base_url != f"http://127.0.0.1:{url.port}"
            or not internal_token
        ):
            raise ValueError("Tool transport requires the private IPv4 loopback listener")
        self.client = httpx.Client(
            base_url=base_url, headers={"X-ProofGate-Internal": internal_token},
            timeout=3, trust_env=False, follow_redirects=False,
        )

    def close(self) -> None:
        self.client.close()

    def invoke(self, ctx: RunContext, tool: str, request: ToolRequest) -> tuple[int | None, ToolResponse]:
        if tool not in TOOLS:
            raise ValueError("Unsupported replay tool")
        path = f"/internal/v1/sessions/{ctx.session_id}/runs/{ctx.run_id}/tools/{tool}"
        try:
            response = self.client.post(path, json=request)
        except httpx.RequestError:
            return None, unknown(request)
        if response.status_code != 200:
            return response.status_code, unknown(request)
        try:
            reply = _Reply.model_validate(response.json())
        except (ValueError, ValidationError):
            return response.status_code, unknown(request)
        if reply.attempt_id != request["attempt_id"] or reply.business_key != request["business_key"]:
            return response.status_code, unknown(request)
        return response.status_code, {
            "attempt_id": reply.attempt_id, "business_key": reply.business_key,
            "outcome": reply.outcome, "result": reply.result,
            "error_code": reply.error_code, "effect_id": reply.effect_id,
        }
