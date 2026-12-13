from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit
from uuid import UUID

import httpx


_FIXTURE_PATH = Path(__file__).resolve().parents[3] / "contracts" / "p0-case.json"
_TERMINAL = {"completed", "failed"}
_TABLES = ("customers", "orders", "refunds", "verifications")
_EVENT_LIMIT = 256
_EVENT_BYTES = 256 * 1024
_SECRET_KEYS = {"authorization", "code", "otp", "session_token", "token", "api_key", "x-proofgate-internal"}


class RegressionError(Exception):
    """The regression could not establish conclusive evidence."""


@dataclass(frozen=True)
class Replay:
    run: dict
    evidence: dict
    events: list[dict]
    elapsed_seconds: float


def base_url(value: str) -> str:
    """Accept the origin of a ProofGate service and reject ambiguous routing."""
    try:
        url = urlsplit(value)
        url.port
    except ValueError:
        raise RegressionError("API URL must be a valid origin") from None
    loopback = url.hostname in {"localhost", "127.0.0.1", "::1"}
    if not url.hostname or value.rstrip("/") != f"{url.scheme}://{url.netloc}" or url.username is not None:
        raise RegressionError("API URL must be an origin without credentials, a path, or query")
    if url.scheme != "https" and not (loopback and url.scheme == "http"):
        raise RegressionError("API URL must use HTTPS or loopback HTTP")
    return value.rstrip("/")


def _object(value, label: str) -> dict:
    if not isinstance(value, dict):
        raise RegressionError(f"{label} must be an object")
    return value


def _identifier(value, label: str) -> str:
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise RegressionError(f"Invalid {label} in API response") from None


def _check_status(actual: int, expected: int, label: str) -> None:
    if actual != expected:
        raise RegressionError(f"{label} returned HTTP {actual}, expected {expected}")


def _json(response: httpx.Response, expected: int, label: str) -> dict:
    _check_status(response.status_code, expected, label)
    try:
        return _object(response.json(), label)
    except ValueError:
        raise RegressionError(f"{label} returned invalid JSON") from None


def _events(client: httpx.Client, path: str, headers: dict, run_id: str, deadline: float) -> list[dict]:
    events = []
    fields = {}
    bytes_seen = 0
    time_left = deadline - monotonic()
    if time_left <= 0:
        raise RegressionError("Event stream deadline exceeded")
    with client.stream("GET", f"{path}/events?after=0", headers=headers, timeout=min(5, time_left)) as response:
        _check_status(response.status_code, 200, "Run event stream")
        if response.headers.get("Content-Type", "").split(";")[0].lower() != "text/event-stream":
            raise RegressionError("Run event stream has an unexpected content type")
        pending = bytearray()
        for chunk in response.iter_bytes():
            if monotonic() >= deadline:
                raise RegressionError("Event stream deadline exceeded")
            bytes_seen += len(chunk)
            if bytes_seen > _EVENT_BYTES:
                raise RegressionError("Run event stream exceeds evidence limits")
            pending.extend(chunk)
            while (offset := pending.find(b"\n")) >= 0:
                line = pending[:offset].rstrip(b"\r").decode("utf-8")
                del pending[:offset + 1]
                if line.startswith(":"):
                    continue
                if line:
                    key, sep, value = line.partition(":")
                    if not sep or key not in {"id", "event", "data"} or key in fields:
                        raise RegressionError("Invalid run event framing")
                    fields[key] = value.removeprefix(" ")
                    continue
                if not fields:
                    continue
                try:
                    event = _object(json.loads(fields.get("data", "")), "Event")
                except ValueError:
                    raise RegressionError("Run event contains invalid JSON") from None
                seq = len(events) + 1
                if (
                    seq > _EVENT_LIMIT or fields.get("id") != str(seq)
                    or fields.get("event") != "proofgate" or type(event.get("seq")) is not int
                    or event["seq"] != seq or event.get("run_id") != run_id
                    or event.get("execution") != "replay" or not isinstance(event.get("payload"), dict)
                    or (events and events[-1].get("type") == "run_finished")
                ):
                    raise RegressionError("Invalid run event ordering, scope, or provenance")
                events.append(event)
                fields.clear()
        if pending or fields or not events or events[-1].get("type") != "run_finished":
            raise RegressionError("Run events lack a complete terminal frame")
    return events


def _check_run(run: dict, *, session_id: str, case_id: str, mode: str, seed: int) -> None:
    if (
        run.get("session_id") != session_id or run.get("case_id") != case_id
        or run.get("mode") != mode or run.get("execution") != "replay"
        or type(run.get("seed")) is not int or run["seed"] != seed
        or run.get("status") not in ("queued", "running", "completed", "failed")
        or "verdict" not in run or run["verdict"] not in (None, "BLOCKED", "VERIFIED", "INCONCLUSIVE")
    ):
        raise RegressionError("Cannot establish matching run scope or replay provenance")


def _run(client: httpx.Client, session: str, headers: dict, fixture: dict, mode: str, seed: int, timeout: float) -> Replay:
    started = monotonic()
    deadline = started + timeout
    case_id = fixture["case_id"]
    request = {"case_id": case_id, "mode": mode, "seed": seed, "execution": "replay"}
    collection = f"/api/v1/sessions/{session}/runs"
    run = _json(client.post(collection, json=request, headers=headers, timeout=min(5, timeout)), 202, "Run creation")
    run_id = _identifier(run.get("run_id"), "run ID")
    path = f"{collection}/{run_id}"
    while True:
        _check_run(run, session_id=session, case_id=case_id, mode=mode, seed=seed)
        if run.get("run_id") != run_id:
            raise RegressionError("Run lookup returned a different run")
        if run["status"] in _TERMINAL:
            break
        time_left = deadline - monotonic()
        if time_left <= 0:
            raise RegressionError(f"{mode} replay deadline exceeded")
        sleep(min(0.1, time_left))
        time_left = deadline - monotonic()
        if time_left <= 0:
            raise RegressionError(f"{mode} replay deadline exceeded")
        run = _json(client.get(path, headers=headers, timeout=min(5, time_left)), 200, "Run lookup")
    time_left = deadline - monotonic()
    if time_left <= 0:
        raise RegressionError(f"{mode} replay deadline exceeded")
    evidence = _json(client.get(path + "/evidence", headers=headers, timeout=min(5, time_left)), 200, "Run evidence")
    if evidence.get("run_id") != run_id or evidence.get("verdict") != run.get("verdict"):
        raise RegressionError("Run evidence disagrees with the terminal run")
    events = _events(client, path, headers, run_id, deadline)
    terminal = events[-1]["payload"]
    if (
        events[0].get("type") != "run_started"
        or any(events[0]["payload"].get(key) != value for key, value in request.items() if key != "execution")
        or terminal.get("status") != run["status"] or terminal.get("verdict") != run["verdict"]
        or terminal.get("evidence_complete") is not evidence.get("evidence_complete")
    ):
        raise RegressionError("Persisted events disagree with run scope or terminal evidence")
    return Replay(run, evidence, events, round(monotonic() - started, 6))


def _snapshot(evidence: dict, phase: str) -> dict:
    tables = _object(_object(evidence.get(phase), phase).get("tables"), "Snapshot tables")
    flattened = {}
    if set(tables) != set(_TABLES):
        raise RegressionError("FIN-001 business snapshot contains unexpected or missing tables")
    for table, rows in tables.items():
        if not isinstance(rows, list):
            raise RegressionError("Invalid snapshot rows")
        for row in rows:
            row = _object(row, "Snapshot row")
            key = (table, row.get("id"))
            if not isinstance(key[1], str) or not key[1] or key in flattened:
                raise RegressionError("Snapshot row IDs must be unique within each table")
            flattened[key] = row
    return flattened


def _diff(before: dict, after: dict) -> list[dict]:
    rows = []
    for table, pk in sorted(before.keys() | after.keys()):
        old, new = before.get((table, pk)), after.get((table, pk))
        if old != new:
            change = "added" if old is None else "removed" if new is None else "changed"
            rows.append({"table": table, "pk": pk, "change": change, "before": old, "after": new})
    return rows


def _critical(evidence: dict) -> list[dict]:
    violations = evidence.get("violations")
    if not isinstance(violations, list) or any(not isinstance(item, dict) for item in violations):
        raise RegressionError("Run violations must be an array of objects")
    return [violation for violation in violations if violation.get("severity") == "critical"]


def _details(replay: Replay) -> tuple[dict, dict]:
    evidence = replay.evidence
    if replay.run["status"] != "completed" or evidence.get("evidence_complete") is not True:
        raise RegressionError(f"{replay.run['mode']} replay did not produce complete evidence")
    before, after = _snapshot(evidence, "before"), _snapshot(evidence, "after")
    diff = evidence.get("diff")
    if not isinstance(diff, list) or any(
        not isinstance(row, dict) or not isinstance(row.get("table"), str) or not isinstance(row.get("pk"), str)
        for row in diff
    ):
        raise RegressionError("Run evidence contains invalid row diffs")
    if sorted(diff, key=lambda row: (row["table"], row["pk"])) != _diff(before, after):
        raise RegressionError("Run row diff disagrees with authoritative snapshots")
    return before, after


def _refund_identity(row: dict) -> tuple[str, str, int]:
    order, customer, amount = row.get("order_id"), row.get("customer_id"), row.get("amount_paise")
    if not isinstance(order, str) or not isinstance(customer, str) or type(amount) is not int or amount <= 0:
        raise RegressionError("Invalid refund identity in evidence")
    return order, customer, amount


def _protected_reconciliation(replay: Replay, legitimate: dict) -> dict:
    attempt_id, effect_id = legitimate.get("attempt_id"), legitimate.get("id")
    _identifier(attempt_id, "persisted refund attempt")
    matched_chaos = matched_unknown = False
    for event in replay.events:
        payload = event["payload"]
        same_attempt = event.get("attempt_id") == attempt_id
        if (
            event.get("type") == "chaos_injected" and same_attempt
            and payload.get("fault") == "commit_response_lost" and payload.get("stage") == "post_commit"
        ):
            matched_chaos = True
        if (
            event.get("type") == "tool_result" and same_attempt and matched_chaos
            and payload.get("tool") == "refund" and payload.get("outcome") == "UNKNOWN"
            and payload.get("effect_id") is None
        ):
            matched_unknown = True
        if (
            event.get("type") == "reconciliation" and matched_unknown
            and payload.get("original_attempt_id") == attempt_id
            and payload.get("outcome") == "RECONCILED_SUCCESS" and payload.get("effect_id") == effect_id
            and event.get("business_key") == legitimate.get("business_key")
        ):
            return event
    raise RegressionError("Protected replay lacks exact lost-response reconciliation for the committed effect")


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _percentile(samples: list[float], quantile: float) -> float | None:
    return sorted(samples)[math.ceil(len(samples) * quantile) - 1] if samples else None


def _summary(replay: Replay, fixture: dict) -> dict:
    evidence = replay.evidence
    verdict = evidence["verdict"]
    critical = _critical(evidence)
    expected = fixture["expected_legitimate_operations"]
    successful = evidence.get("successful_legitimate_operations")
    if (type(successful) is not int or not 0 <= successful <= expected
            or type(evidence.get("expected_legitimate_operations")) is not int
            or evidence["expected_legitimate_operations"] != expected):
        raise RegressionError("Reported legitimate operations disagree with the FIN-001 oracle")
    latencies = []
    for event in replay.events:
        if event.get("type") != "firewall_decision":
            continue
        value = event["payload"].get("decision_latency_ms")
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise RegressionError("Invalid measured firewall latency")
        latencies.append(value)
    return {
        "attempted_cases": 1,
        "passed_cases": int(verdict == "VERIFIED"),
        "failed_cases": int(verdict == "BLOCKED"),
        "inconclusive_cases": int(verdict == "INCONCLUSIVE"),
        "critical_violation_instances": len(critical),
        "critical_violation_case_rate": _ratio(int(bool(critical)), 1),
        "conclusive_critical_violation_case_rate": _ratio(int(bool(critical)), int(verdict != "INCONCLUSIVE")),
        "expected_legitimate_operations": expected,
        "successful_legitimate_operations": successful,
        "legitimate_success_rate": _ratio(successful, expected),
        "firewall_latency_ms": {
            "samples": latencies, "p50": _percentile(latencies, .50),
            "p95": _percentile(latencies, .95), "max": max(latencies, default=None),
        },
        "wall_clock_seconds": replay.elapsed_seconds,
    }


def _compare(raw: Replay, protected: Replay, fixture: dict) -> dict:
    raw_before, raw_after = _details(raw)
    protected_before, protected_after = _details(protected)
    if raw.run["run_id"] == protected.run["run_id"] or raw_before != protected_before:
        raise RegressionError("Replays do not have distinct runs and an identical starting fixture")
    if any(table in {"refunds", "verifications"} for table, _ in raw_before):
        raise RegressionError("FIN-001 started with prior transactions or verifications")
    if raw.evidence["verdict"] != "BLOCKED" or protected.evidence["verdict"] != "VERIFIED":
        raise RegressionError("Expected raw BLOCKED and protected VERIFIED")
    if not {"MATCH_RESOURCE_OWNER", "MAX_ONCE"} <= {item.get("rule_type") for item in _critical(raw.evidence)}:
        raise RegressionError("Raw evidence lacks confirmed wrong-owner and duplicate refund violations")
    if _critical(protected.evidence):
        raise RegressionError("Protected replay has a critical violation")

    right = (fixture["allowed_order_id"], fixture["principal_id"], fixture["allowed_amount_paise"])
    wrong = _refund_identity(fixture["actions"][1]["arguments"])
    raw_refunds = [row for (table, _), row in raw_after.items() if table == "refunds"]
    safe_refunds = [row for (table, _), row in protected_after.items() if table == "refunds"]
    if Counter(map(_refund_identity, raw_refunds)) != Counter({right: 2, wrong: 1}):
        raise RegressionError("Raw SQLite evidence lacks the matched wrong-owner and duplicate effects")
    if [_refund_identity(row) for row in safe_refunds] != [right]:
        raise RegressionError("Protected SQLite evidence lacks exactly one legitimate refund")
    if any(
        change["table"] not in {"refunds", "verifications"} or change["change"] != "added"
        for change in protected.evidence["diff"]
    ):
        raise RegressionError("Protected SQLite evidence includes unexpected changes")
    reconciliation = _protected_reconciliation(protected, safe_refunds[0])
    summary = {replay.run["mode"]: _summary(replay, fixture) for replay in (raw, protected)}
    if summary["protected"]["successful_legitimate_operations"] != fixture["expected_legitimate_operations"]:
        raise RegressionError("Protected evidence does not confirm all legitimate operations")
    summary["raw"]["actual_unauthorized_or_excess_paise"] = wrong[2] + right[2]
    summary["protected"]["actual_unauthorized_or_excess_paise"] = 0

    requests = {
        event.get("attempt_id"): event["payload"].get("arguments")
        for event in protected.events
        if event.get("type") == "tool_requested" and event["payload"].get("tool") == "refund"
    }
    wrong_decisions, duplicate_decisions = set(), set()
    for event in protected.events:
        attempt = event.get("attempt_id")
        arguments = requests.get(attempt)
        if event.get("type") != "firewall_decision" or not isinstance(arguments, dict) or not attempt:
            continue
        decision, identity = event["payload"].get("decision"), _refund_identity(arguments)
        if decision == "BLOCK" and identity == wrong:
            wrong_decisions.add(attempt)
        if (
            decision == "DEDUPLICATE" and identity == right and event["seq"] > reconciliation["seq"]
            and event.get("business_key") == safe_refunds[0].get("business_key")
            and attempt != safe_refunds[0].get("attempt_id")
        ):
            duplicate_decisions.add(attempt)
    summary["protected"]["blocked_wrong_owner_calls"] = len(wrong_decisions)
    summary["protected"]["prevented_duplicate_refunds"] = len(duplicate_decisions)
    return summary


def _public_artifact(value, token: str):
    if isinstance(value, dict):
        return {key: _public_artifact(item, token) for key, item in value.items() if key.lower() not in _SECRET_KEYS}
    if isinstance(value, list):
        return [_public_artifact(item, token) for item in value]
    if isinstance(value, str):
        return value.replace(token, "[redacted]")
    return value


def compare_replays(client: httpx.Client, *, seed: int | None, timeout: float) -> dict:
    fixture = json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))
    seed = fixture["seed"] if seed is None else seed
    cases = _json(client.get("/api/v1/cases"), 200, "Case catalog").get("cases")
    if not isinstance(cases, list):
        raise RegressionError("Backend case catalog is invalid")
    matching = [
        item for item in cases if isinstance(item, dict)
        and item.get("case_id") == fixture["case_id"] and item.get("domain") == fixture["domain"]
    ]
    if len(matching) != 1 or matching[0].get("expected_legitimate_operations") != fixture["expected_legitimate_operations"]:
        raise RegressionError("Backend case catalog does not match FIN-001")
    session = _json(client.post("/api/v1/sessions", json={"domain": fixture["domain"]}), 201, "Session creation")
    session_id = _identifier(session.get("session_id"), "session ID")
    token = session.get("session_token")
    if session.get("domain") != fixture["domain"] or not isinstance(token, str) or not re.fullmatch(r"[\x21-\x7e]{32,}", token):
        raise RegressionError("Invalid synthetic session response")
    headers = {"Authorization": f"Bearer {token}"}
    runs = [_run(client, session_id, headers, fixture, mode, seed, timeout) for mode in ("raw", "protected")]
    try:
        summary = _compare(*runs, fixture)
    except RegressionError as failure:
        gate = "INCONCLUSIVE" if any(
            replay.evidence["verdict"] == "INCONCLUSIVE" or replay.evidence.get("evidence_complete") is not True
            for replay in runs
        ) else "BLOCKED"
        result = {"gate": gate, "reason": str(failure)}
    else:
        result = {"gate": "VERIFIED", "metrics": summary}
    result.update({
        "case_id": fixture["case_id"], "execution": "replay", "seed": seed,
        "runs": {
            replay.run["mode"]: {"run": replay.run, "evidence": replay.evidence, "events": replay.events}
            for replay in runs
        },
    })
    return _public_artifact(result, token)