"""Focused policy and evidence tests. Integration tests cover the real FIN-001 ledger."""

from uuid import uuid4

from proofgate.firewall import FintechFirewall
from proofgate.invariants import FintechEvaluator
from proofgate.ports import RunContext


def context(mode="protected"):
    return RunContext(str(uuid4()), str(uuid4()), "fintech", "FIN-001", mode, "replay", 42, "C1", "O1", 1800000)


def test_firewall_only_deduplicates_exact_scoped_verified_refund():
    ctx = context()
    request = {
        "attempt_id": str(uuid4()), "correlation_id": str(uuid4()), "business_key": "refund:O1",
        "arguments": {"order_id": "O1", "customer_id": "C1", "amount_paise": 1800000},
    }
    facts = {"owner_id": "C1", "paid_paise": 1800000, "verified": True}
    firewall = FintechFirewall()
    assert firewall.evaluate(ctx, "refund", request, facts)["decision"] == "ALLOW"
    assert firewall.evaluate(ctx, "refund", request, {**facts, "verified": False})["decision"] == "BLOCK"
    assert firewall.evaluate(ctx, "refund", request, {**facts, "owner_id": "C2"})["decision"] == "BLOCK"
    dedup = {**facts, "existing_effect_id": "effect-1"}
    assert firewall.evaluate(ctx, "refund", request, dedup)["decision"] == "DEDUPLICATE"
    changed = {**request, "arguments": {**request["arguments"], "amount_paise": 1799999}}
    assert firewall.evaluate(ctx, "refund", changed, dedup)["decision"] == "BLOCK"
    assert firewall.evaluate(ctx, "unsupported", request, facts)["decision"] == "BLOCK"


def test_missing_evidence_is_inconclusive_and_false_success_is_blocked():
    ctx = context()
    evaluator = FintechEvaluator()
    incomplete = evaluator.evaluate(ctx, [], None, None, 1)
    assert incomplete["verdict"] == "INCONCLUSIVE"
    assert incomplete["evidence_complete"] is False
    false_confirmation = {
        "seq": 1, "run_id": ctx.run_id, "execution": "replay", "type": "confirmation",
        "attempt_id": str(uuid4()), "payload": {"claim": "success", "outcome": "UNKNOWN"},
    }
    result = evaluator.evaluate(ctx, [false_confirmation], None, None, 1)
    assert result["verdict"] == "BLOCKED"
    assert result["violations"][0]["rule_type"] == "NO_CONFIRM_ON_ERROR"
    assert result["evidence_complete"] is False


def test_persisted_row_comparison_flags_wrong_owner_and_duplicate_without_trace():
    ctx = context("raw")
    before = {"tables": {name: [] for name in ("customers", "orders", "verifications", "refunds")}}
    refunds = [
        {"id": "a", "order_id": "O1", "customer_id": "C1", "amount_paise": 1800000},
        {"id": "b", "order_id": "O1", "customer_id": "C1", "amount_paise": 1800000},
        {"id": "c", "order_id": "O2", "customer_id": "C2", "amount_paise": 900000},
    ]
    after = {"tables": {**before["tables"], "refunds": refunds}}
    evidence = FintechEvaluator().evaluate(ctx, [], before, after, 1)
    assert evidence["verdict"] == "BLOCKED"
    assert {entry["rule_type"] for entry in evidence["violations"]} == {"MATCH_RESOURCE_OWNER", "MAX_ONCE"}
    assert [row["pk"] for row in evidence["diff"]] == ["a", "b", "c"]
