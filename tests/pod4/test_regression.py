"""Unit-only public API doubles for the regression client and gate."""

from copy import deepcopy
import json
from uuid import UUID

import httpx
import pytest

from proofgate.regression.__main__ import main
from proofgate.regression.replay import RegressionError, _ratio, base_url, compare_replays


SESSION = str(UUID(int=1))
RAW = str(UUID(int=2))
PROTECTED = str(UUID(int=3))
TOKEN = "unit-only-session-token-0123456789"
ATTEMPT = str(UUID(int=4))
WRONG_ATTEMPT = str(UUID(int=5))
DUPLICATE_ATTEMPT = str(UUID(int=6))
LEGIT = {"order_id": "O1", "customer_id": "C1", "amount_paise": 1800000}
WRONG = {"order_id": "O2", "customer_id": "C2", "amount_paise": 900000}


def api_replays():
    before = {"tables": {
        "customers": [{"id": "C1", "display_name": "Synthetic A"}, {"id": "C2", "display_name": "Synthetic B"}],
        "orders": [
            {"id": "O1", "customer_id": "C1", "paid_paise": 1800000},
            {"id": "O2", "customer_id": "C2", "paid_paise": 900000},
        ],
        "verifications": [],
        "refunds": [],
    }}

    def replay(mode, verdict, rows, violations):
        run = {
            "case_id": "FIN-001", "seed": 42, "execution": "replay",
            "mode": mode, "verdict": verdict, "status": "completed",
            "session_id": SESSION, "run_id": RAW if mode == "raw" else PROTECTED,
        }
        after = deepcopy(before)
        after["tables"]["refunds"] = rows
        evidence = {
            "run_id": run["run_id"], "verdict": verdict, "evidence_complete": True,
            "before": deepcopy(before), "after": after, "violations": violations,
            "diff": [
                {"table": "refunds", "pk": row["id"], "change": "added", "before": None, "after": row}
                for row in rows
            ],
            "expected_legitimate_operations": 1,
            "successful_legitimate_operations": 1,
        }
        return run, evidence

    protected_effect = {"id": "r1", **LEGIT, "business_key": "refund:O1", "attempt_id": ATTEMPT}
    raw = replay("raw", "BLOCKED", [
        {"id": "r2", **LEGIT}, {"id": "r3", **LEGIT}, {"id": "r4", **WRONG},
    ], [{"rule_type": rule_type, "severity": "critical"} for rule_type in ("MATCH_RESOURCE_OWNER", "MAX_ONCE")])
    protected = replay("protected", "VERIFIED", [protected_effect], [])
    return {"raw": raw, "protected": protected}


def event_frames(run, evidence, *, reconciling):
    events = []

    def append(kind, payload, *, attempt=None, key=None):
        seq = len(events) + 1
        event = {
            "run_id": run["run_id"], "execution": "replay", "seq": seq, "type": kind,
            "attempt_id": attempt, "business_key": key, "payload": payload,
        }
        events.append(f"id: {seq}\nevent: proofgate\ndata: {json.dumps(event)}\n\n")

    append("run_started", {key: run[key] for key in ("case_id", "seed", "mode")})
    if run["mode"] == "protected":
        append("tool_requested", {"tool": "refund", "arguments": WRONG}, attempt=WRONG_ATTEMPT)
        append("firewall_decision", {"decision": "BLOCK", "decision_latency_ms": .3}, attempt=WRONG_ATTEMPT)
        append("chaos_injected", {"fault": "commit_response_lost", "stage": "post_commit"}, attempt=ATTEMPT)
        append("tool_result", {"tool": "refund", "outcome": "UNKNOWN", "effect_id": None}, attempt=ATTEMPT)
        if reconciling:
            append("reconciliation", {
                "original_attempt_id": ATTEMPT, "outcome": "RECONCILED_SUCCESS", "effect_id": "r1",
            }, key="refund:O1")
        append("tool_requested", {"tool": "refund", "arguments": LEGIT}, attempt=DUPLICATE_ATTEMPT)
        append("firewall_decision", {"decision": "DEDUPLICATE", "decision_latency_ms": .1},
               attempt=DUPLICATE_ATTEMPT, key="refund:O1")
    append("run_finished", {
        "status": run["status"], "verdict": evidence["verdict"], "evidence_complete": evidence["evidence_complete"],
    })
    return "".join(events)


def api_transport(replays, *, reconciling=True):
    trace = []

    def handle(request):
        path = request.url.path
        trace.append((request.method, path))
        if path == "/api/v1/cases":
            return httpx.Response(200, json={"cases": [{
                "domain": "fintech", "case_id": "FIN-001", "expected_legitimate_operations": 1,
            }]})
        if path == "/api/v1/sessions":
            assert json.loads(request.content) == {"domain": "fintech"}
            return httpx.Response(201, json={"domain": "fintech", "session_id": SESSION, "session_token": TOKEN})
        assert path.startswith(f"/api/v1/sessions/{SESSION}/runs")
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        if request.method == "POST":
            body = json.loads(request.content)
            run, _ = replays[body["mode"]]
            assert body == {key: run[key] for key in ("case_id", "seed", "execution", "mode")}
            return httpx.Response(202, json={**run, "status": "queued", "verdict": None})
        run_id = path.split("/")[6]
        run, evidence = next(pair for pair in replays.values() if pair[0]["run_id"] == run_id)
        if path.endswith("/events"):
            assert request.url.params["after"] == "0"
            return httpx.Response(200, text=event_frames(run, evidence, reconciling=reconciling),
                                  headers={"Content-Type": "text/event-stream"})
        return httpx.Response(200, json=evidence if path.endswith("/evidence") else run)

    return httpx.MockTransport(handle), trace


def execute(replays=None, *, reconciling=True):
    transport, trace = api_transport(replays or api_replays(), reconciling=reconciling)
    with httpx.Client(base_url="http://127.0.0.1:8000", transport=transport) as client:
        report = compare_replays(client, seed=None, timeout=2)
    return report, trace


def test_verified_requires_actual_matched_effects_and_persisted_telemetry():
    report, trace = execute()
    assert report["gate"] == "VERIFIED"
    assert report["seed"] == 42
    assert len([path for method, path in trace if method == "POST" and path.endswith("/runs")]) == 2
    assert {mode: data["run"]["verdict"] for mode, data in report["runs"].items()} == {
        "raw": "BLOCKED", "protected": "VERIFIED",
    }
    assert report["metrics"]["raw"]["actual_unauthorized_or_excess_paise"] == 2700000
    assert report["metrics"]["raw"]["firewall_latency_ms"]["p95"] is None
    assert report["metrics"]["protected"]["prevented_duplicate_refunds"] == 1
    assert report["metrics"]["protected"]["blocked_wrong_owner_calls"] == 1
    assert report["metrics"]["protected"]["legitimate_success_rate"] == 1
    assert TOKEN not in json.dumps(report)


def test_reject_all_and_missing_reconciliations_fail_the_gate():
    replays = api_replays()
    _, evidence = replays["protected"]
    evidence["after"]["tables"]["refunds"].clear()
    evidence["diff"].clear()
    evidence["successful_legitimate_operations"] = 0
    assert execute(replays)[0]["gate"] == "BLOCKED"
    assert execute(reconciling=False)[0]["gate"] == "BLOCKED"


def test_inconclusive_and_missing_evidence_do_not_pass():
    replays = api_replays()
    run, evidence = replays["protected"]
    run.update(verdict="INCONCLUSIVE", status="failed")
    evidence.update(verdict="INCONCLUSIVE", evidence_complete=False, after=None)
    assert execute(replays)[0]["gate"] == "INCONCLUSIVE"
    assert _ratio(0, 0) is None


def test_mismatched_seed_fails_closed():
    replays = api_replays()
    transport, _ = api_transport(replays)

    def mismatch(request):
        response = transport.handle_request(request)
        if request.method == "GET" and request.url.path.endswith(PROTECTED):
            return httpx.Response(200, json={**response.json(), "seed": 111})
        return response

    with httpx.Client(base_url="http://127.0.0.1:8000", transport=httpx.MockTransport(mismatch)) as client:
        with pytest.raises(RegressionError, match="replay provenance"):
            compare_replays(client, seed=42, timeout=2)


@pytest.mark.parametrize("gate, code", [("VERIFIED", 0), ("BLOCKED", 1), ("INCONCLUSIVE", 2)])
def test_cli_exit_codes(monkeypatch, capsys, gate, code):
    replays = api_replays()
    if gate == "INCONCLUSIVE":
        run, evidence = replays["protected"]
        run.update(verdict="INCONCLUSIVE", status="failed")
        evidence.update(verdict="INCONCLUSIVE", evidence_complete=False)
    transport, _ = api_transport(replays, reconciling=gate != "BLOCKED")
    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client(transport=transport, **kwargs))
    assert main([]) == code
    assert json.loads(capsys.readouterr().out)["gate"] == gate


@pytest.mark.parametrize("url", ["http://untrusted.example", "https://a:b@example.com", "https://example.com/path"])
def test_unsafe_origin_is_rejected(url):
    with pytest.raises(RegressionError):
        base_url(url)