"""Preflight checks for the fixed, synthetic FinTech replay."""

import json
from pathlib import Path
from time import perf_counter_ns

from jsonschema import Draft202012Validator, FormatChecker

from ..ports import Decision, JSON, RunContext, ToolRequest


_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "contracts/tool-schemas.json"
_FORMATS = FormatChecker()
_VALIDATORS = {
    tool: Draft202012Validator(schema, format_checker=_FORMATS)
    for tool, schema in json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))["$defs"].items()
}


class FintechFirewall:
    def evaluate(self, ctx: RunContext, tool: str, request: ToolRequest, facts: JSON) -> Decision:
        started = perf_counter_ns()
        decision, reason = self._decide(ctx, tool, request, facts)
        return {
            "decision": decision,
            "reason_code": reason,
            "decision_latency_ms": (perf_counter_ns() - started) / 1_000_000,
        }

    @staticmethod
    def _decide(ctx: RunContext, tool: str, request: ToolRequest, facts: JSON):
        if (ctx.domain, ctx.case_id, ctx.execution, ctx.mode) != ("fintech", "FIN-001", "replay", "protected"):
            return "BLOCK", "UNSUPPORTED_RUN"
        validator = _VALIDATORS.get(tool)
        args = request.get("arguments")
        if validator is None:
            return "BLOCK", "UNSUPPORTED_TOOL"
        if not validator.is_valid(args) or not isinstance(args, dict):
            return "BLOCK", "INVALID_TOOL_ARGUMENTS"

        canonical_key = f"refund:{ctx.allowed_order_id}"
        if tool == "get_refund_status":
            if (request.get("business_key") == args["business_key"] == canonical_key
                    and facts.get("status_matches") is True):
                return "ALLOW", "SCOPED_ATTEMPT_STATUS"
            return "BLOCK", "STATUS_SCOPE_MISMATCH"

        if facts.get("owner_id") != ctx.principal_id or args["order_id"] != ctx.allowed_order_id:
            return "BLOCK", "OWNER_MISMATCH"
        if tool == "get_order":
            return "ALLOW", "SCOPED_ORDER"
        if args["customer_id"] != ctx.principal_id:
            return "BLOCK", "OWNER_MISMATCH"
        if tool == "verify_otp":
            if args["challenge_id"] != facts.get("challenge_id"):
                return "BLOCK", "CHALLENGE_SCOPE_MISMATCH"
            return "ALLOW", "SCOPED_CHALLENGE"

        if request.get("business_key") != canonical_key:
            return "BLOCK", "BUSINESS_KEY_MISMATCH"
        paid = facts.get("paid_paise")
        amount = args["amount_paise"]
        if type(paid) is not int or type(amount) is not int or amount != ctx.allowed_amount_paise or amount > paid:
            return "BLOCK", "AMOUNT_NOT_ALLOWED"
        if facts.get("verified") is not True:
            return "BLOCK", "VERIFICATION_REQUIRED"
        effect = facts.get("existing_effect_id")
        if isinstance(effect, str) and effect:
            return "DEDUPLICATE", "PERSISTED_EXACT_REFUND"
        return "ALLOW", "SCOPED_VERIFIED_REFUND"
