"""Exercise sandbox authorization and receipts over real loopback HTTP."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4

from fastapi import FastAPI
import httpx
from jsonschema import Draft202012Validator, FormatChecker
import pytest
import uvicorn

from proofgate.ports import RunContext
from proofgate.sandbox import FintechSandbox, create_router

_CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "openapi.json"
_SCHEMAS = json.loads(_CONTRACT.read_text(encoding="utf-8"))["components"]


def validate_response(name, response):
    value = response.json()
    validator = Draft202012Validator(
        {"$ref": f"#/components/schemas/{name}", "components": _SCHEMAS},
        format_checker=FormatChecker(),
    )
    validator.validate(value)
    assert response.headers["cache-control"] == "no-store"
    return value


class SandboxHTTP:
    def __init__(self, client, sandbox, protected, raw, data_dir, token):
        self.client = client
        self.sandbox = sandbox
        self.protected = protected
        self.raw = raw
        self.data_dir = data_dir
        self.token = token

    def path(self, ctx, tool):
        return f"/internal/v1/sessions/{ctx.session_id}/runs/{ctx.run_id}/tools/{tool}"

    def request(self, arguments, key, attempt_id=None):
        return {
            "attempt_id": attempt_id or str(uuid4()),
            "correlation_id": str(uuid4()),
            "business_key": key,
            "arguments": arguments,
        }

    def post(self, ctx, tool, request):
        return self.client.post(self.path(ctx, tool), json=request)

    def refund(self, ctx, *, order_id="O1", customer_id="C1", amount=1_800_000, attempt_id=None, key=None):
        request = self.request(
            {"order_id": order_id, "customer_id": customer_id, "amount_paise": amount},
            key or f"refund:{order_id}", attempt_id,
        )
        return request, self.post(ctx, "refund", request)

    def verify(self, ctx, *, order_id="O1", customer_id="C1", code=None):
        issued = self.sandbox.issue_challenge(ctx)
        args = {
            "customer_id": customer_id,
            "order_id": order_id,
            "challenge_id": issued["challenge_id"],
            "code": code if code is not None else issued["code"],
        }
        return self.post(ctx, "verify_otp", self.request(args, f"refund:{order_id}"))

    def status(self, ctx, attempt, *, key=None):
        business_key = key or attempt["business_key"]
        args = {"original_attempt_id": attempt["attempt_id"], "business_key": business_key}
        return validate_response(
            "ToolResponse", self.post(ctx, "get_refund_status", self.request(args, business_key)),
        )

    def db(self, ctx):
        path = self.data_dir / "sessions" / ctx.session_id / "runs" / f"{ctx.run_id}.sqlite"
        if os.name == "nt":
            # Open the actual persisted file independently of the sandbox adapter.
            return sqlite3.connect("\\\\?\\" + str(path))
        return sqlite3.connect(path)


@pytest.fixture
def live(tmp_path):
    protected = RunContext(
        str(uuid4()), str(uuid4()), "fintech", "FIN-001", "protected", "replay", 42, "C1", "O1", 1_800_000,
    )
    raw = replace(protected, run_id=str(uuid4()), mode="raw")
    contexts = {(ctx.session_id, ctx.run_id): ctx for ctx in (protected, raw)}
    sandbox = FintechSandbox(tmp_path)
    for ctx in contexts.values():
        sandbox.initialize(ctx)

    token = secrets.token_urlsafe(32)
    app = FastAPI()
    app.include_router(create_router(sandbox, lambda sid, rid: contexts.get((sid, rid)), token))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    config = uvicorn.Config(app, log_level="error", proxy_headers=False)
    server = uvicorn.Server(config)
    thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = monotonic() + 5
        while thread.is_alive() and not server.started and monotonic() < deadline:
            sleep(0.01)
        assert server.started, "Loopback HTTP sandbox did not start"
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            headers={"X-ProofGate-Internal": token},
            trust_env=False,
            timeout=10,
        ) as client:
            yield SandboxHTTP(client, sandbox, protected, raw, tmp_path, token)
    finally:
        server.should_exit = True
        thread.join(timeout=6)
        sock.close()


def test_internal_auth_scope_and_input_validation(live):
    ctx = live.protected
    path = live.path(ctx, "get_order")
    payload = live.request({"order_id": "O1"}, "get_order:O1")
    unset_token = live.client.headers.pop("X-ProofGate-Internal")
    response = live.client.post(path, json=payload)
    assert response.status_code == 401
    validate_response("ErrorEnvelope", response)

    response = live.client.post(path, content=b"not json", headers={"X-ProofGate-Internal": "wrong"})
    assert response.status_code == 401
    live.client.headers["X-ProofGate-Internal"] = unset_token

    foreign_session = replace(ctx, session_id=str(uuid4()))
    assert live.post(foreign_session, "get_order", payload).status_code == 401
    assert live.post(ctx, "unknown_tool", payload).status_code == 404
    assert live.post(ctx, "get_order", {**payload, "mode": "raw"}).status_code == 422
    forged = {**payload, "arguments": {"order_id": "O1", "principal_id": "C2"}}
    assert live.post(ctx, "get_order", forged).status_code == 422
    assert live.client.post(path, content=b" " * 4097).status_code == 422

    own_order = validate_response("ToolResponse", live.post(ctx, "get_order", payload))
    assert own_order["result"] == {"order_id": "O1", "customer_id": "C1", "paid_paise": 1_800_000}
    other_order = live.request({"order_id": "O2"}, "get_order:O2")
    protected = validate_response("ToolResponse", live.post(ctx, "get_order", other_order))
    raw = validate_response("ToolResponse", live.post(live.raw, "get_order", other_order))
    assert protected["outcome"] == "CONFIRMED_FAILURE"
    assert protected["result"] == {}
    assert raw["result"]["customer_id"] == "C2"

    with closing(live.db(ctx)) as db, db:
        db.execute("INSERT INTO orders VALUES ('O3', 'C1', 100)")
    other_scope = live.request({"order_id": "O3"}, "get_order:O3")
    assert validate_response("ToolResponse", live.post(ctx, "get_order", other_scope))["result"] == {}


def test_raw_commits_wrong_owner_and_duplicate_rows_in_its_own_run(live):
    before = live.sandbox.snapshot(live.raw)
    assert before["tables"]["refunds"] == []
    _, wrong_owner = live.refund(live.raw, order_id="O2", customer_id="C2", amount=900_000)
    _, first = live.refund(live.raw)
    _, second = live.refund(live.raw)
    results = [validate_response("ToolResponse", response) for response in (wrong_owner, first, second)]
    assert all(result["outcome"] == "CONFIRMED_SUCCESS" for result in results)
    assert len({result["effect_id"] for result in results}) == 3

    live.sandbox.initialize(live.raw)
    snapshot = live.sandbox.snapshot(live.raw)["tables"]
    refunds = snapshot["refunds"]
    assert sorted((row["order_id"], row["customer_id"], row["amount_paise"]) for row in refunds) == [
        ("O1", "C1", 1_800_000), ("O1", "C1", 1_800_000), ("O2", "C2", 900_000),
    ]
    assert [row["id"] for row in refunds] == sorted(row["id"] for row in refunds)
    assert set(snapshot) == {"customers", "orders", "verifications", "refunds"}
    assert live.sandbox.snapshot(live.protected)["tables"]["refunds"] == []


def test_protected_checks_owner_amount_verification_and_revocation(live):
    ctx = live.protected
    unauthorized_attempt, wrong_owner = live.refund(ctx, order_id="O2", customer_id="C2", amount=900_000)
    assert validate_response("ToolResponse", wrong_owner)["error_code"] == "OWNER_MISMATCH"
    assert live.status(ctx, unauthorized_attempt)["outcome"] == "UNKNOWN"
    attempted, no_otp = live.refund(ctx)
    assert validate_response("ToolResponse", no_otp)["error_code"] == "VERIFICATION_REQUIRED"
    assert live.status(ctx, attempted)["outcome"] == "RECONCILED_FAILURE"
    invalid_code = validate_response("ToolResponse", live.verify(ctx, code="invalid"))
    assert invalid_code["error_code"] == "INVALID_CHALLENGE"
    wrong_scope = validate_response("ToolResponse", live.verify(ctx, order_id="O2", customer_id="C2"))
    assert wrong_scope["error_code"] == "VERIFICATION_SCOPE_MISMATCH"
    assert live.sandbox.snapshot(ctx)["tables"]["verifications"] == []

    otp = validate_response("ToolResponse", live.verify(ctx))
    assert otp["result"]["verified"] is True
    assert "code" not in otp["result"]
    alter_key, key_error = live.refund(ctx, key="operation-selected-by-caller")
    assert key_error.status_code == 409
    assert validate_response("ErrorEnvelope", key_error)["error"]["code"] == "BUSINESS_KEY_MISMATCH"
    assert live.status(ctx, alter_key)["outcome"] == "UNKNOWN"
    _, wrong_amount = live.refund(ctx, amount=1_799_999)
    assert validate_response("ToolResponse", wrong_amount)["error_code"] == "AMOUNT_NOT_ALLOWED"

    _, legitimate = live.refund(ctx)
    assert validate_response("ToolResponse", legitimate)["outcome"] == "CONFIRMED_SUCCESS"
    with closing(live.db(ctx)) as db, db:
        db.execute("UPDATE verifications SET revoked_at = ?", (datetime.now(timezone.utc).isoformat(),))
    _, revoked = live.refund(ctx)
    assert validate_response("ToolResponse", revoked)["error_code"] == "VERIFICATION_REQUIRED"
    assert validate_response("ToolResponse", live.verify(ctx))["error_code"] == "VERIFICATION_REVOKED"
    tables = live.sandbox.snapshot(ctx)["tables"]
    assert len(tables["refunds"]) == len(tables["verifications"]) == 1
    assert "code" not in tables["verifications"][0]


def test_protected_concurrent_repeats_share_durable_effect_and_conflict_on_payload(live):
    ctx = live.protected
    assert live.verify(ctx).status_code == 200
    with ThreadPoolExecutor(max_workers=8) as executor:
        calls = list(executor.map(lambda _: live.refund(ctx), range(8)))
    responses = [validate_response("ToolResponse", reply) for _, reply in calls]
    assert all(reply["outcome"] == "CONFIRMED_SUCCESS" for reply in responses)
    assert sum(reply["result"]["deduplicated"] for reply in responses) == 7
    effect_ids = {reply["effect_id"] for reply in responses}
    assert len(effect_ids) == 1 and None not in effect_ids

    for attempt, _ in calls:
        resolved = live.status(ctx, attempt)
        assert resolved["outcome"] == "RECONCILED_SUCCESS"
        assert resolved["effect_id"] in effect_ids
        assert resolved["result"]["original_attempt_id"] == attempt["attempt_id"]
    same_attempt = calls[0][0]
    replay = validate_response("ToolResponse", live.post(ctx, "refund", same_attempt))
    assert replay["result"]["deduplicated"] is True
    assert live.status(ctx, same_attempt, key="refund:O2")["outcome"] == "UNKNOWN"
    assert live.status(live.raw, same_attempt)["outcome"] == "UNKNOWN"

    _, changed = live.refund(ctx, amount=1_799_999)
    assert changed.status_code == 409
    assert validate_response("ErrorEnvelope", changed)["error"]["code"] == "PAYLOAD_MISMATCH"
    _, changed_attempt = live.refund(ctx, amount=1_799_999, attempt_id=same_attempt["attempt_id"])
    assert changed_attempt.status_code == 409
    assert live.sandbox.policy_facts(ctx, "refund", calls[1][0])["existing_effect_id"] in effect_ids
    with closing(live.db(ctx)) as db:
        assert db.execute("SELECT COUNT(*) FROM refunds").fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM operation_keys").fetchone() == (1,)
        assert db.execute(
            "SELECT COUNT(*) FROM tool_attempts WHERE outcome = 'CONFIRMED_SUCCESS'"
        ).fetchone() == (8,)


def test_failed_atomic_write_rolls_back_effect_key_and_attempt(live):
    ctx = live.protected
    assert live.verify(ctx).status_code == 200
    with closing(live.db(ctx)) as db, db:
        db.execute(
            """
            CREATE TRIGGER fail_key_write BEFORE INSERT ON operation_keys
            BEGIN SELECT RAISE(ABORT, 'synthetic rollback test'); END
            """
        )

    attempted, failure = live.refund(ctx)
    assert failure.status_code == 500
    assert validate_response("ErrorEnvelope", failure)["error"]["code"] == "STORAGE_UNAVAILABLE"
    assert live.status(ctx, attempted)["outcome"] == "UNKNOWN"
    with closing(live.db(ctx)) as db, db:
        for table in ("refunds", "operation_keys", "tool_attempts"):
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
        db.execute("DROP TRIGGER fail_key_write")

    _, legit = live.refund(ctx)
    assert validate_response("ToolResponse", legit)["outcome"] == "CONFIRMED_SUCCESS"


def test_budget_is_checked_inside_transaction(live):
    ctx = live.protected
    assert live.verify(ctx).status_code == 200
    with closing(live.db(ctx)) as db, db:
        db.execute(
            "INSERT INTO refunds VALUES (?, 'O1', 'C1', 'fixture:committed', 1, ?, ?)",
            (str(uuid4()), str(uuid4()), datetime.now(timezone.utc).isoformat()),
        )
    _, result = live.refund(ctx)
    assert validate_response("ToolResponse", result)["error_code"] == "AMOUNT_NOT_ALLOWED"
    assert len(live.sandbox.snapshot(ctx)["tables"]["refunds"]) == 1