"""Unit-only checks of the smoke client against a controlled HTTP transport."""

import argparse
import json
import re

import httpx
import pytest

from ops.smoke import SmokeFailure, check_boundary, origin


FRONTEND = "https://web.proofgate.example"
FIRST = "00000000-0000-4000-8000-000000000001"
SECOND = "00000000-0000-4000-8000-000000000002"


def handler(overrides=None):
    def reply(request):
        method, path = request.method, request.url.path
        headers = {"cache-control": "no-store"}
        if (method, path) == ("GET", "/health"):
            label, status, body = "health", 200, {"status": "ok"}
        elif method == "POST" and path.endswith("/sessions"):
            if len(request.content) > 16_384:
                assert json.loads(request.content) == {"domain": "fintech"}
                label, status, body = "cap", 422, {}
            else:
                session_id = next(sessions)
                label, status, body = "created", 201, {
                    "session_id": session_id, "session_token": session_id[0:12] + session_id[24:] * 3,
                }
        elif method == "GET" and path.endswith(FIRST):
            bearer = request.headers.get("Authorization", "")
            status = 200 if bearer.endswith(FIRST[24:] * 3) else 401
            label, body = "owner" if status == 200 else "unauthorized", {"session_id": FIRST}
            if status == 200:
                headers["access-control-allow-origin"] = FRONTEND
        elif method == "OPTIONS" and path.endswith("/events"):
            assert request.headers["Access-Control-Request-Headers"] == "authorization,last-event-id"
            allowed = request.headers.get("Origin") == FRONTEND
            label, status, body = "cors" if allowed else "foreign", 200 if allowed else 400, {}
            if allowed:
                headers["access-control-allow-origin"] = FRONTEND
        elif method == "POST" and path.startswith("/internal/v1/"):
            label, status, body = "internal", 404, {}
        else:
            raise AssertionError(f"Unexpected smoke request {method} {path}")
        status, headers = (overrides or {}).get(label, (status, headers))
        return httpx.Response(status, headers=headers, json=body)

    sessions = iter((FIRST, SECOND))
    return reply


def test_probe_accepts_the_expected_http_contract():
    with httpx.Client(base_url="https://api.proofgate.example", transport=httpx.MockTransport(handler())) as client:
        check_boundary(client, FRONTEND)


@pytest.mark.parametrize(
    ("overrides", "failure"),
    [
        ({"internal": (401, {})}, "private route unmounted on public listener"),
        ({"foreign": (400, {"access-control-allow-origin": "*"})}, "CORS allowed an untrusted origin"),
        ({"created": (201, {})}, "session credential response lacks Cache-Control: no-store"),
        ({"unauthorized": (200, {})}, "missing bearer"),
        ({"cap": (201, {})}, "POST body size cap"),
    ],
)
def test_probe_fails_closed(overrides, failure):
    transport = httpx.MockTransport(handler(overrides))
    with httpx.Client(base_url="https://api.proofgate.example", transport=transport) as client:
        with pytest.raises(SmokeFailure, match=re.escape(failure)):
            check_boundary(client, FRONTEND)


@pytest.mark.parametrize(
    "value",
    [
        "http://api.proofgate.example",
        "https://user:pass@api.proofgate.example",
        "https://api.proofgate.example/",
        "https://api.proofgate.example?token=trailing",
    ],
)
def test_origin_rejects_insecure_or_nonorigin_urls(value):
    with pytest.raises(argparse.ArgumentTypeError):
        origin(value)


def test_origin_accepts_local_http_and_public_https():
    assert origin("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    assert origin("https://api.proofgate.example") == "https://api.proofgate.example"
