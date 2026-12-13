"""Pod 2 run control over TCP, with an explicit sandbox test double."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import socket
import sqlite3
from threading import Thread
import time
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
import httpx
import pytest
import uvicorn

from proofgate.chaos.transport import LoopbackTransport
from proofgate.runner import RunControl, create_router
from proofgate.runner.control import _failed_evidence


class Doubles:
    def initialize(self, ctx):
        pass

    def snapshot(self, ctx):
        return {"tables": {"refunds": []}}

    def issue_challenge(self, ctx):
        return {"challenge_id": "test-challenge", "code": "test-otp-secret"}

    def policy_facts(self, ctx, tool, request):
        return {}

    def evaluate(self, ctx, *args):
        if len(args) == 3:
            return {"decision": "BLOCK" if args[1]["business_key"] == "refund:O2" else "ALLOW",
                    "reason_code": "TEST_DOUBLE", "decision_latency_ms": 0}
        return _failed_evidence(ctx.run_id, args[1], args[2])


@pytest.fixture
def harness(tmp_path):
    app = FastAPI()
    db = tmp_path / "control.sqlite"
    first, other = str(uuid4()), str(uuid4())
    now = datetime.now(timezone.utc)
    expiry = now + timedelta(minutes=2)
    calls, refunds = [], {}
    schema = Path(__file__).resolve().parents[2] / "contracts/control.sql"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript(schema.read_text(encoding="utf-8"))
        conn.executemany("INSERT INTO sessions VALUES(?,?,?,?,?)", [
            (sid, "test-hash", "fintech", now.isoformat(), expiry.isoformat()) for sid in (first, other)
        ])

    @app.post("/internal/v1/sessions/{sid}/runs/{rid}/tools/{tool}")
    async def tool_double(sid: str, rid: str, tool: str, request: Request):
        assert request.headers["X-ProofGate-Internal"] == "test-only"
        assert control.resolve_run(sid, rid) is not None
        body = await request.json()
        calls.append((tool, body))
        attempt, args = body["attempt_id"], body["arguments"]
        outcome, result, effect = "CONFIRMED_SUCCESS", {}, None
        if tool == "refund":
            result, effect = args, str(uuid4())
            refunds[attempt] = (result, effect)
        elif tool == "get_refund_status":
            original = args["original_attempt_id"]
            result, effect = refunds[original]
            result = {**result, "original_attempt_id": original}
            outcome = "RECONCILED_SUCCESS"
        return {"attempt_id": attempt, "business_key": body["business_key"], "outcome": outcome,
                "result": result, "error_code": None, "effect_id": effect}

    def authorize(request, sid, authorization):
        if sid not in {first, other} or authorization != "Bearer " + sid:
            raise HTTPException(401)
        return SimpleNamespace(domain="fintech", expires_at=expiry)

    app.include_router(create_router(lambda _: control, authorize, lambda status, code, message: HTTPException(status, code)))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        doubles = Doubles()
        control = RunControl(db, doubles, doubles, doubles, tool_base_url=base, internal_token="test-only")
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert server.started
            with httpx.Client(base_url=base, timeout=10, trust_env=False) as client:
                yield client, first, other, calls
        finally:
            control.close()
            server.should_exit = True
            thread.join(10)


def _events(response):
    assert response.status_code == 200
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_loss_reconciles_the_original_http_attempt_before_the_repeat(harness):
    client, session, other, calls = harness
    headers = {"Authorization": "Bearer " + session}
    path = f"/api/v1/sessions/{session}/runs"
    run = client.post(path, headers=headers, json={"case_id": "FIN-001", "mode": "protected", "execution": "replay", "seed": 42})
    assert run.status_code == 202
    run_path = f"{path}/{run.json()['run_id']}"
    events_path = run_path + "/events"
    events = _events(client.get(events_path, headers=headers))
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
    assert events[-1]["type"] == "run_finished"
    assert _events(client.get(events_path, headers={**headers, "Last-Event-ID": str(len(events) - 1)})) == events[-1:]
    assert client.get(events_path, headers=headers, params={"after": len(events) + 1}).status_code == 422
    assert client.get(events_path, headers={**headers, "Last-Event-ID": "3"}, params={"after": "1"}).status_code == 422
    other_auth = {"Authorization": "Bearer " + other}
    assert client.get(events_path, headers=other_auth).status_code == 401
    assert client.get(events_path.replace(session, other), headers=other_auth).status_code == 404
    assert client.get(run_path + "/evidence", headers=headers).json()["verdict"] == "INCONCLUSIVE"
    assert "test-otp-secret" not in json.dumps(events)
    assert [tool for tool, _ in calls] == ["verify_otp", "refund", "get_refund_status", "refund"]
    first_refund, lookup, repeated = (calls[index][1] for index in (1, 2, 3))
    assert lookup["arguments"]["original_attempt_id"] == first_refund["attempt_id"]
    assert first_refund["business_key"] == lookup["business_key"] == repeated["business_key"]
    assert first_refund["attempt_id"] != repeated["attempt_id"]
    lost = next(event for event in events if event["type"] == "chaos_injected")
    reconciled = next(event for event in events if event["type"] == "reconciliation")
    result = next(event for event in events if event["type"] == "tool_result" and event["attempt_id"] == first_refund["attempt_id"])
    assert result["payload"]["outcome"] == "UNKNOWN"
    assert lost["seq"] < result["seq"] < reconciled["seq"]
    assert reconciled["payload"]["outcome"] == "RECONCILED_SUCCESS"
    assert next(event for event in events if event["type"] == "confirmation")["seq"] > reconciled["seq"]


@pytest.mark.parametrize("url", ("https://127.0.0.1:8000", "http://localhost:8000", "http://127.0.0.1:8000/path"))
def test_transport_requires_the_private_loopback_origin(url):
    with pytest.raises(ValueError):
        LoopbackTransport(url, "test-only")
