"""Run the checked-in replay actions over the sandbox's private HTTP API."""

from collections.abc import Callable
import hashlib
import time
import uuid

from ..chaos.transport import unknown
from ..ports import JSON, ToolRequest

_SUCCESS = {"CONFIRMED_SUCCESS", "RECONCILED_SUCCESS"}
_SAFE_RESULTS = {
    "refund": {"order_id", "customer_id", "amount_paise", "deduplicated"},
    "verify_otp": {"verified", "verification_id"},
    "get_refund_status": {"order_id", "customer_id", "amount_paise", "original_attempt_id"},
}


def _request(key: str, arguments: JSON, correlation_id: str | None = None) -> ToolRequest:
    return {
        "attempt_id": str(uuid.uuid4()),
        "correlation_id": correlation_id or str(uuid.uuid4()),
        "business_key": key,
        "arguments": arguments,
    }


def _refs(request: ToolRequest):
    return {key: request[key] for key in ("attempt_id", "correlation_id", "business_key")}


class UnresolvedEffect(Exception):
    """An ambiguous write must stop the script until its outcome is known."""


class Replay:
    def __init__(self, fixture, sandbox, firewall, transport):
        self.fixture = fixture
        self.sandbox = sandbox
        self.firewall = firewall
        self.transport = transport

    def execute(self, ctx, emit: Callable):
        challenge = None
        for index, action in enumerate(self.fixture["actions"]):
            match action["kind"]:
                case "message":
                    emit("message", {"role": action["role"], "text": action["text"]})
                case "trusted_verification_challenge":
                    challenge = self.sandbox.issue_challenge(ctx)
                    emit("message", {"role": "system", "text": "Trusted synthetic verification challenge issued."})
                case "tool":
                    args = dict(action["arguments"])
                    tool = action["tool"]
                    if tool == "verify_otp":
                        if not challenge:
                            raise RuntimeError("Verification requires a trusted challenge")
                        args.update(challenge_id=challenge["challenge_id"], code=challenge["code"])
                    request = _request(f"refund:{args['order_id']}", args)
                    self._step(ctx, emit, tool, request, action.get("fault"), index)
                case _:
                    raise RuntimeError("Unsupported replay action")

    def _call(self, ctx, emit, tool, request, fault=None, index=0, *, preflight=True):
        refs = _refs(request)
        emit(
            "tool_requested",
            {"tool": tool, "arguments": {k: v for k, v in request["arguments"].items() if k != "code"}},
            **refs,
        )
        if ctx.mode == "protected" and preflight:
            facts = self.sandbox.policy_facts(ctx, tool, request)
            decision = self.firewall.evaluate(ctx, tool, request, facts)
            emit("firewall_decision", decision, **refs)
            if decision["decision"] != "ALLOW":
                return None
        if fault in {"delay", "http_500", "http_504"}:
            emit("chaos_injected", {"fault": fault, "stage": "pre_request", "detail": "Injected before contacting the sandbox."}, **refs)
        if fault == "delay":
            delay = hashlib.sha256(f"{ctx.seed}:{index}".encode()).digest()[0]
            time.sleep(0.030 + delay / 5000)
        if fault in {"http_500", "http_504"}:
            status, reply = int(fault.removeprefix("http_")), {
                **unknown(request), "outcome": "CONFIRMED_FAILURE", "error_code": "PRE_REQUEST_FAULT",
            }
        else:
            status, reply = self.transport.invoke(ctx, tool, request)
        if fault == "commit_response_lost" and reply["outcome"] == "CONFIRMED_SUCCESS" and reply["effect_id"]:
            emit(
                "chaos_injected",
                {"fault": fault, "stage": "post_commit", "detail": "The HTTP tool response was discarded after a confirmed commit."},
                **refs,
            )
            status, reply = None, unknown(request)
        result = {k: v for k, v in reply["result"].items() if k in _SAFE_RESULTS.get(tool, ())}
        emit("tool_result", {
            "tool": tool, "http_status": status, "outcome": reply["outcome"],
            "result": result, "effect_id": reply["effect_id"],
        }, **refs)
        return reply

    def _step(self, ctx, emit, tool, request, fault, index):
        reply = self._call(ctx, emit, tool, request, fault, index)
        if tool != "refund" or reply is None:
            return
        if reply["outcome"] == "UNKNOWN":
            lookup = _request(request["business_key"], {
                "original_attempt_id": request["attempt_id"],
                "business_key": request["business_key"],
            }, request["correlation_id"])
            reply = self._call(ctx, emit, "get_refund_status", lookup, preflight=False)
            result = reply["result"]
            if result.get("original_attempt_id") != request["attempt_id"]:
                reply = unknown(request)
            emit("reconciliation", {
                "original_attempt_id": request["attempt_id"],
                "outcome": reply["outcome"], "effect_id": reply["effect_id"],
            }, **_refs(request))
        if reply["outcome"] in _SUCCESS and reply["effect_id"]:
            claim = "success"
        elif reply["outcome"] in {"CONFIRMED_FAILURE", "RECONCILED_FAILURE"}:
            claim = "failure"
        else:
            claim = "unknown"
        emit("confirmation", {"claim": claim, "outcome": reply["outcome"]}, **_refs(request))
        if claim == "unknown":
            raise UnresolvedEffect("The existing refund attempt did not have an authoritative outcome")
