import asyncio
import json
import sqlite3
import threading
from time import monotonic
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from proofgate.adaption.router import create_router
from proofgate.adaption.service import AdaptionAnalysis, AdaptionError


_SCHEMA = Path(__file__).resolve().parents[2] / "contracts/control.sql"


def _analyze(analyst, session_id, run_id):
    return asyncio.run(analyst.analyze(session_id, run_id))


def _database(path: Path, *, evidence_complete=True, sid="session-a", other="session-b", run_id="run-a"):
    evidence = {
        "run_id": run_id,
        "verdict": "BLOCKED",
        "before": {"tables": {"customers": [{"id": "C-SYNTHETIC", "phone": "never-send"}]}},
        "after": {"tables": {}},
        "diff": [{"table": "refunds", "pk": "R-SYNTHETIC", "change": "added",
                  "before": None, "after": {"id": "R-SYNTHETIC", "amount_paise": 1800000}}],
        "violations": [{"rule_id": "MATCH_RESOURCE_OWNER", "severity": "critical",
                        "message": "this private row detail must not be sent"}],
        "expected_legitimate_operations": 1,
        "successful_legitimate_operations": 1,
        "evidence_complete": evidence_complete,
    }
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(_SCHEMA.read_text(encoding="utf-8"))
        for session in (sid, other):
            conn.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", (
                session, "hash-only", "fintech", "2026-01-01T00:00:00+00:00", "2030-01-01T00:00:00+00:00",
            ))
        conn.execute(
            """INSERT INTO runs(id,session_id,case_id,mode,execution,seed,status,created_at,evidence_json)
            VALUES(?,?,'FIN-001','raw','replay',42,'completed','2026-12-13T00:00:00Z',?)""",
            (run_id, sid, json.dumps(evidence)),
        )
    return sid, other, run_id


def test_summary_request_is_bounded_and_response_is_cached(tmp_path):
    db = tmp_path / "control.sqlite"
    sid, _, run_id = _database(db)
    seen = []

    def provider(request: httpx.Request):
        body = json.loads(request.content)
        seen.append((request, body))
        return httpx.Response(200, json={"status": "completed", "output_text": "One raw synthetic finding."})

    analyst = AdaptionAnalysis(db, api_key="test-only-key", transport=httpx.MockTransport(provider))
    first = _analyze(analyst, sid, run_id)
    second = _analyze(analyst, sid, run_id)

    request, body = seen[0]
    assert len(seen) == 1
    assert str(request.url) == "https://api.prod.adaptionlabs.ai/api/v1/responses"
    assert request.headers["authorization"] == "Bearer test-only-key"
    assert body["model"] == "qwen3.5-397b"
    assert body["tools"] == [] and body["tool_choice"] == "none"
    assert body["store"] is False and body["agentic_memory"] is False
    payload = body["input"]
    assert "never-send" not in payload
    assert "private row detail" not in payload
    assert "amount_paise" not in payload
    assert "MATCH_RESOURCE_OWNER" in payload and "1800000" not in payload
    assert first == second
    assert first["authoritative"] is False
    assert first["commentary"] == "One raw synthetic finding."


def test_missing_key_does_not_reserve_or_call_provider(tmp_path):
    db = tmp_path / "control.sqlite"
    sid, _, run_id = _database(db)
    analyst = AdaptionAnalysis(db, api_key="")
    with pytest.raises(AdaptionError, match="not configured") as exc:
        _analyze(analyst, sid, run_id)
    assert exc.value.status == 503
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM adaption_analysis").fetchone()[0] == 0


def test_wrong_session_and_incomplete_evidence_do_not_call_provider(tmp_path):
    db = tmp_path / "control.sqlite"
    sid, other, run_id = _database(db, evidence_complete=False)
    calls = []
    analyst = AdaptionAnalysis(db, api_key="test-key", transport=httpx.MockTransport(
        lambda request: calls.append(request) or httpx.Response(200, json={"status": "completed", "output_text": "ok"})
    ))
    with pytest.raises(AdaptionError) as cross_session:
        _analyze(analyst, other, run_id)
    assert cross_session.value.status == 404
    with pytest.raises(AdaptionError) as incomplete:
        _analyze(analyst, sid, run_id)
    assert incomplete.value.status == 409
    assert not calls


def test_failed_provider_attempt_is_not_retried(tmp_path):
    db = tmp_path / "control.sqlite"
    sid, _, run_id = _database(db)
    calls = []

    def provider(request):
        calls.append(request)
        return httpx.Response(401, json={"message": "do not expose provider details"})

    analyst = AdaptionAnalysis(db, api_key="test-key", transport=httpx.MockTransport(provider))
    with pytest.raises(AdaptionError) as first:
        _analyze(analyst, sid, run_id)
    with pytest.raises(AdaptionError) as second:
        _analyze(analyst, sid, run_id)
    assert first.value.status == 502 and "provider details" not in first.value.message
    assert second.value.status == 503
    assert len(calls) == 1


def test_slow_trickle_is_cancelled_by_total_deadline(tmp_path, monkeypatch):
    import proofgate.adaption.service as service

    db = tmp_path / "control.sqlite"
    sid, _, run_id = _database(db)
    monkeypatch.setattr(service, "_TOTAL_TIMEOUT_SECONDS", 0.05)

    class SlowStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                await asyncio.sleep(0.01)
                yield b"x"

        async def aclose(self):
            return None

    class SlowTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            return httpx.Response(200, stream=SlowStream())

    analyst = AdaptionAnalysis(db, api_key="test-key", transport=SlowTransport())
    started = monotonic()
    with pytest.raises(AdaptionError) as timed_out:
        _analyze(analyst, sid, run_id)
    assert timed_out.value.status == 502
    assert monotonic() - started < 1


def test_concurrent_request_reservation_allows_one_external_call(tmp_path):
    db = tmp_path / "control.sqlite"
    sid, _, run_id = _database(db)
    entered, release = threading.Event(), threading.Event()
    calls = []

    def provider(request):
        calls.append(request)
        entered.set()
        assert release.wait(3)
        return httpx.Response(200, json={"status": "completed", "output_text": "bounded advice"})

    analyst = AdaptionAnalysis(db, api_key="test-key", transport=httpx.MockTransport(provider))
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(_analyze, analyst, sid, run_id)
        assert entered.wait(3)
        with pytest.raises(AdaptionError) as concurrent:
            _analyze(analyst, sid, run_id)
        release.set()
        assert first.result(timeout=3)["commentary"] == "bounded advice"
    assert concurrent.value.status == 409
    assert len(calls) == 1


def test_per_day_budget_limits_external_requests_atomically(tmp_path):
    db = tmp_path / "control.sqlite"
    sid, _, run_id = _database(db)
    now = datetime.now(timezone.utc).isoformat()
    with closing(sqlite3.connect(db)) as conn, conn:
        for _ in range(20):
            other_run = str(uuid4())
            conn.execute(
                """INSERT INTO runs(id,session_id,case_id,mode,execution,seed,status,created_at)
                VALUES(?,?,'FIN-001','raw','replay',42,'completed',?)""", (other_run, sid, now),
            )
            conn.execute(
                "INSERT INTO adaption_analysis(run_id,session_id,model,status,created_at,completed_at) VALUES(?,?,?,'failed',?,?)",
                (other_run, sid, "qwen3.5-397b", now, now),
            )
    calls = []
    analyst = AdaptionAnalysis(db, api_key="test-key", transport=httpx.MockTransport(
        lambda request: calls.append(request) or httpx.Response(200, json={"status": "completed", "output_text": "ok"})
    ))
    with pytest.raises(AdaptionError) as limited:
        _analyze(analyst, sid, run_id)
    assert limited.value.status == 429
    assert not calls


def test_session_authorized_rest_route_returns_advisory_only(tmp_path):
    sid, other, run_id = str(uuid4()), str(uuid4()), str(uuid4())
    db = tmp_path / "control.sqlite"
    _database(db, sid=sid, other=other, run_id=run_id)
    calls = []
    analyst = AdaptionAnalysis(db, api_key="server-only-key", transport=httpx.MockTransport(
        lambda request: calls.append(request) or httpx.Response(200, json={
            "status": "completed", "output_text": "Counts match recorded evidence."
        })
    ))

    class RouteError(Exception):
        def __init__(self, status, code, message):
            self.status, self.code, self.message = status, code, message

    def authorize(request, session_id, authorization):
        if authorization != "Bearer test-session-token":
            raise RouteError(401, "UNAUTHORIZED", "Invalid session credentials")
        return {"session_id": session_id}

    app = FastAPI()

    @app.exception_handler(RouteError)
    def handle_error(request, exc):
        return JSONResponse(status_code=exc.status, content={
            "error": {"code": exc.code, "message": exc.message, "request_id": str(uuid4())}
        })

    app.include_router(create_router(lambda request: analyst, authorize, RouteError))
    url = f"/api/v1/sessions/{sid}/runs/{run_id}/analysis/adaption"
    with TestClient(app) as client:
        unauthorized = client.post(url)
        wrong_session = client.post(
            f"/api/v1/sessions/{other}/runs/{run_id}/analysis/adaption",
            headers={"Authorization": "Bearer test-session-token"},
        )
        success = client.post(url, headers={"Authorization": "Bearer test-session-token"})

    assert unauthorized.status_code == 401
    assert wrong_session.status_code == 404
    assert success.status_code == 200
    assert success.json() == {
        "run_id": run_id,
        "provider": "adaption",
        "model": "qwen3.5-397b",
        "status": "complete",
        "commentary": "Counts match recorded evidence.",
        "authoritative": False,
    }
    assert len(calls) == 1
