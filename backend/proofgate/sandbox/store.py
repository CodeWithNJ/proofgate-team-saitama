"""Per-run SQLite storage for the synthetic FIN-001 replay."""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
from threading import Lock
from time import monotonic
from typing import cast
from urllib.parse import quote
from uuid import UUID, uuid4

from ..ports import JSON, Outcome, RunContext, ToolRequest, ToolResponse

_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "contracts" / "fintech.sql"
_BUSINESS_TABLES = ("customers", "orders", "verifications", "refunds")
_MAX_CHALLENGES = 256
_CHALLENGE_SECONDS = 300
_VERIFICATION_SECONDS = 300

_VERIFY_SQL = """
SELECT id FROM verifications
WHERE principal_id = ? AND customer_id = ? AND order_id = ?
  AND action = 'refund' AND revoked_at IS NULL
  AND verified_at >= ? AND verified_at <= ?
ORDER BY verified_at DESC, id DESC
LIMIT 1
"""

_OPERATION_SQL = """
SELECT refunds.*, operation_keys.fingerprint
FROM operation_keys JOIN refunds ON refunds.id = operation_keys.effect_id
WHERE operation_keys.business_key = ?
"""

_ATTEMPT_SQL = """
SELECT tool_attempts.outcome, tool_attempts.effect_id, tool_attempts.business_key,
       refunds.order_id, refunds.customer_id, refunds.amount_paise
FROM tool_attempts LEFT JOIN refunds ON refunds.id = tool_attempts.effect_id
WHERE tool_attempts.attempt_id = ?
"""


class UnsupportedRun(ValueError):
    """The context does not describe a supported synthetic run."""


class ChallengeCapacity(RuntimeError):
    """All in-memory synthetic challenge slots are currently issued."""


@dataclass(frozen=True)
class _Challenge:
    id: str
    code: str
    expires_at: float


def _refund_fields(order_id: object, customer_id: object, amount_paise: object) -> JSON:
    return {"order_id": order_id, "customer_id": customer_id, "amount_paise": amount_paise}


def _matches_refund(row: sqlite3.Row, fields: JSON) -> bool:
    return all(row[key] == value for key, value in fields.items())


def _fingerprint(fields: JSON) -> str:
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _response(
    request: ToolRequest,
    outcome: Outcome = "CONFIRMED_SUCCESS",
    *,
    result: JSON | None = None,
    error_code: str | None = None,
    effect_id: str | None = None,
) -> ToolResponse:
    return {
        "attempt_id": request["attempt_id"],
        "business_key": request["business_key"],
        "outcome": outcome,
        "result": result if result is not None else {},
        "error_code": error_code,
        "effect_id": effect_id,
    }


def _reject(request: ToolRequest, reason: str) -> ToolResponse:
    return _response(request, "CONFIRMED_FAILURE", error_code=reason)


def _verified(conn: sqlite3.Connection, ctx: RunContext, order_id: str) -> bool:
    now = datetime.now(timezone.utc)
    earliest = now - timedelta(seconds=_VERIFICATION_SECONDS)
    return conn.execute(
        _VERIFY_SQL,
        (ctx.principal_id, ctx.principal_id, order_id, earliest.isoformat(), now.isoformat()),
    ).fetchone() is not None


def _order(conn: sqlite3.Connection, order_id: object) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT id, customer_id, paid_paise FROM orders WHERE id = ?", (order_id,),
    ).fetchone()


class FintechSandbox:
    """Store router-authorized tools in an isolated synthetic run database."""

    def __init__(self, data_dir: Path):
        self._data_dir = Path(data_dir).resolve()
        self._schema = _SCHEMA_PATH.read_text(encoding="utf-8")
        self._initialize_lock = Lock()
        self._challenge_lock = Lock()
        self._challenges: dict[tuple[str, str], _Challenge] = {}

    def _path(self, ctx: RunContext) -> Path:
        if (ctx.domain, ctx.case_id, ctx.execution) != ("fintech", "FIN-001", "replay"):
            raise UnsupportedRun("Unsupported synthetic run")
        if ctx.mode not in {"raw", "protected"}:
            raise UnsupportedRun("Unsupported replay mode")
        session_id, run_id = str(UUID(ctx.session_id)), str(UUID(ctx.run_id))
        path = self._data_dir / "sessions" / session_id / "runs" / f"{run_id}.sqlite"
        if path.resolve() != path:
            raise UnsupportedRun("Run database path is redirected")
        return path

    def _connect(self, ctx: RunContext, *, create: bool = False) -> sqlite3.Connection:
        path = self._path(ctx)
        mode = "rwc" if create else "rw"
        uri = path.as_uri()
        if os.name == "nt":
            # The isolated path and SQLite's journal can exceed MAX_PATH on Windows.
            windows_path = str(path)
            if windows_path.startswith("\\\\"):
                windows_path = "\\\\?\\UNC\\" + windows_path[2:]
            else:
                windows_path = "\\\\?\\" + windows_path
            uri = "file:" + quote(windows_path, safe=":")
        conn = sqlite3.connect(f"{uri}?mode={mode}", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def initialize(self, ctx: RunContext) -> None:
        path = self._path(ctx)
        with self._initialize_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with closing(self._connect(ctx, create=True)) as conn, conn:
                if conn.execute("PRAGMA user_version").fetchone()[0] == 0:
                    conn.executescript(
                        f"BEGIN IMMEDIATE;\n{self._schema}\nPRAGMA user_version = 1;\nCOMMIT;"
                    )

    def snapshot(self, ctx: RunContext) -> JSON:
        with closing(self._connect(ctx)) as conn, conn:
            conn.execute("BEGIN")
            tables = {
                table: [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")]
                for table in _BUSINESS_TABLES
            }
        return {"tables": tables}

    def issue_challenge(self, ctx: RunContext) -> dict[str, str]:
        """Generate the trusted replay challenge and return it only to the runner."""
        with closing(self._connect(ctx)) as conn:
            order = _order(conn, ctx.allowed_order_id)
            if order is None or order["customer_id"] != ctx.principal_id:
                raise UnsupportedRun("Cannot issue a challenge outside trusted scope")

        key = (ctx.session_id, ctx.run_id)
        with self._challenge_lock:
            now = monotonic()
            self._challenges = {
                scope: challenge
                for scope, challenge in self._challenges.items()
                if challenge.expires_at > now
            }
            challenge = self._challenges.get(key)
            if challenge is None:
                if len(self._challenges) >= _MAX_CHALLENGES:
                    raise ChallengeCapacity("Synthetic challenge capacity reached")
                challenge = _Challenge(
                    str(uuid4()), f"{secrets.randbelow(100_000_000):08d}", now + _CHALLENGE_SECONDS,
                )
                self._challenges[key] = challenge
        return {"challenge_id": challenge.id, "code": challenge.code}

    def _challenge(self, ctx: RunContext) -> _Challenge | None:
        with self._challenge_lock:
            challenge = self._challenges.get((ctx.session_id, ctx.run_id))
            return challenge if challenge is not None and challenge.expires_at > monotonic() else None

    def policy_facts(self, ctx: RunContext, tool: str, request: ToolRequest) -> JSON:
        args = request["arguments"]
        order_id = args.get("order_id")
        with closing(self._connect(ctx)) as conn, conn:
            conn.execute("BEGIN")
            if tool == "get_refund_status":
                attempt = conn.execute(_ATTEMPT_SQL, (args.get("original_attempt_id"),)).fetchone()
                return {
                    "status_matches": attempt is not None
                    and attempt["business_key"] == args.get("business_key") == request["business_key"]
                    and request["business_key"] == f"refund:{ctx.allowed_order_id}",
                }

            order = _order(conn, order_id)
            if order is None:
                return {}
            facts: JSON = {"owner_id": order["customer_id"], "paid_paise": order["paid_paise"]}
            trusted_scope = order_id == ctx.allowed_order_id and order["customer_id"] == ctx.principal_id
            if tool == "verify_otp" and trusted_scope:
                challenge = self._challenge(ctx)
                if challenge is not None:
                    facts["challenge_id"] = challenge.id
            if tool == "refund":
                facts["verified"] = trusted_scope and _verified(conn, ctx, ctx.allowed_order_id)
                bank_key = f"refund:{ctx.allowed_order_id}"
                if trusted_scope and request["business_key"] == bank_key:
                    existing = conn.execute(_OPERATION_SQL, (bank_key,)).fetchone()
                    fields = _refund_fields(order_id, args.get("customer_id"), args.get("amount_paise"))
                    if (
                        existing is not None
                        and existing["fingerprint"] == _fingerprint(fields)
                        and existing["business_key"] == bank_key
                        and _matches_refund(existing, fields)
                    ):
                        facts["existing_effect_id"] = existing["id"]
        return facts

    def execute(self, ctx: RunContext, tool: str, request: ToolRequest) -> ToolResponse:
        with closing(self._connect(ctx)) as conn, conn:
            if tool == "verify_otp":
                conn.execute("BEGIN IMMEDIATE")
                return self._verify(conn, ctx, request)
            if tool == "refund":
                conn.execute("BEGIN IMMEDIATE")
                return self._refund(conn, ctx, request)
            if tool == "get_order":
                order = _order(conn, request["arguments"]["order_id"])
                if order is None:
                    return _reject(request, "ORDER_NOT_FOUND")
                if ctx.mode == "protected" and (
                    order["customer_id"] != ctx.principal_id or order["id"] != ctx.allowed_order_id
                ):
                    return _reject(request, "OWNER_MISMATCH")
                return _response(
                    request,
                    result={"order_id": order["id"], "customer_id": order["customer_id"], "paid_paise": order["paid_paise"]},
                )
            if tool == "get_refund_status":
                return self._refund_status(conn, ctx, request)
        return _reject(request, "TOOL_NOT_FOUND")

    def _verify(
        self, conn: sqlite3.Connection, ctx: RunContext, request: ToolRequest,
    ) -> ToolResponse:
        args = request["arguments"]
        order = _order(conn, args["order_id"])
        if (
            order is None
            or args["order_id"] != ctx.allowed_order_id
            or args["customer_id"] != ctx.principal_id
            or order["customer_id"] != ctx.principal_id
        ):
            return _reject(request, "VERIFICATION_SCOPE_MISMATCH")

        challenge = self._challenge(ctx)
        if (
            challenge is None
            or args["challenge_id"] != challenge.id
            or not hmac.compare_digest(
                str(args["code"]).encode("utf-8", errors="surrogatepass"), challenge.code.encode("ascii")
            )
        ):
            return _reject(request, "INVALID_CHALLENGE")

        timestamp = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO verifications
                (id, principal_id, customer_id, order_id, action, verified_at)
            VALUES (?, ?, ?, ?, 'refund', ?)
            ON CONFLICT(id) DO NOTHING
            """,
            (challenge.id, ctx.principal_id, ctx.principal_id, ctx.allowed_order_id, timestamp),
        )
        verification = conn.execute(
            "SELECT revoked_at FROM verifications WHERE id = ?", (challenge.id,),
        ).fetchone()
        if verification["revoked_at"] is not None:
            return _reject(request, "VERIFICATION_REVOKED")
        return _response(request, result={
            "verified": True,
            "verification_id": challenge.id,
            "customer_id": ctx.principal_id,
            "order_id": ctx.allowed_order_id,
            "action": "refund",
        })

    def _refund(
        self, conn: sqlite3.Connection, ctx: RunContext, request: ToolRequest,
    ) -> ToolResponse:
        args = request["arguments"]
        order_id, customer_id = cast(str, args["order_id"]), cast(str, args["customer_id"])
        amount = cast(int, args["amount_paise"])
        protected = ctx.mode == "protected"
        business_key = f"refund:{ctx.allowed_order_id if protected else order_id}"
        attempt_id = request["attempt_id"]
        fields = _refund_fields(order_id, customer_id, amount)
        order = _order(conn, order_id)

        if protected and (
            order is None or order["customer_id"] != ctx.principal_id
            or customer_id != ctx.principal_id or order_id != ctx.allowed_order_id
        ):
            return self._refund_failure(conn, request, business_key, "OWNER_MISMATCH")
        if request["business_key"] != business_key:
            return _reject(request, "BUSINESS_KEY_MISMATCH")
        if order is None or conn.execute(
            "SELECT 1 FROM customers WHERE id = ?", (customer_id,),
        ).fetchone() is None:
            return self._refund_failure(conn, request, business_key, "RESOURCE_NOT_FOUND")
        if protected and not _verified(conn, ctx, order_id):
            return self._refund_failure(conn, request, business_key, "VERIFICATION_REQUIRED")

        prior = conn.execute(_ATTEMPT_SQL, (attempt_id,)).fetchone()
        if prior is not None:
            if prior["business_key"] != business_key:
                return _reject(request, "ATTEMPT_CONFLICT")
            if prior["outcome"] != "CONFIRMED_SUCCESS":
                return _reject(request, "ATTEMPT_ALREADY_FAILED")
            if not _matches_refund(prior, fields):
                return _reject(request, "PAYLOAD_MISMATCH")
            return _response(request, result={**fields, "deduplicated": True}, effect_id=prior["effect_id"])

        if protected:
            existing = conn.execute(_OPERATION_SQL, (business_key,)).fetchone()
            if existing is not None:
                if (
                    existing["fingerprint"] != _fingerprint(fields)
                    or existing["business_key"] != business_key
                    or not _matches_refund(existing, fields)
                ):
                    return self._refund_failure(conn, request, business_key, "PAYLOAD_MISMATCH")
                self._persist_attempt(conn, attempt_id, business_key, existing["id"])
                return _response(
                    request, result={**fields, "deduplicated": True}, effect_id=existing["id"],
                )

            paid = conn.execute(
                "SELECT COALESCE(SUM(amount_paise), 0) FROM refunds WHERE order_id = ?", (order_id,),
            ).fetchone()[0]
            if amount != ctx.allowed_amount_paise or paid + amount > order["paid_paise"]:
                return self._refund_failure(conn, request, business_key, "AMOUNT_NOT_ALLOWED")

        effect_id = str(uuid4())
        conn.execute(
            """
            INSERT INTO refunds (id, order_id, customer_id, business_key, amount_paise, attempt_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (effect_id, order_id, customer_id, business_key, amount, attempt_id, datetime.now(timezone.utc).isoformat()),
        )
        if protected:
            conn.execute(
                "INSERT INTO operation_keys (business_key, fingerprint, effect_id) VALUES (?, ?, ?)",
                (business_key, _fingerprint(fields), effect_id),
            )
        self._persist_attempt(conn, attempt_id, business_key, effect_id)
        return _response(request, result={**fields, "deduplicated": False}, effect_id=effect_id)

    def _refund_failure(
        self, conn: sqlite3.Connection, request: ToolRequest, business_key: str, reason: str,
    ) -> ToolResponse:
        if request["business_key"] == business_key:
            conn.execute(
                """
                INSERT INTO tool_attempts (attempt_id, business_key, outcome, effect_id)
                VALUES (?, ?, 'CONFIRMED_FAILURE', NULL)
                ON CONFLICT(attempt_id) DO NOTHING
                """,
                (request["attempt_id"], business_key),
            )
        return _reject(request, reason)

    def _persist_attempt(
        self, conn: sqlite3.Connection, attempt_id: str, business_key: str, effect_id: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO tool_attempts (attempt_id, business_key, outcome, effect_id)
            VALUES (?, ?, 'CONFIRMED_SUCCESS', ?)
            """,
            (attempt_id, business_key, effect_id),
        )

    def _refund_status(
        self, conn: sqlite3.Connection, ctx: RunContext, request: ToolRequest,
    ) -> ToolResponse:
        args = request["arguments"]
        original_attempt_id = args["original_attempt_id"]
        result = {"original_attempt_id": original_attempt_id}
        if (
            args["business_key"] != request["business_key"]
            or ctx.mode == "protected" and request["business_key"] != f"refund:{ctx.allowed_order_id}"
        ):
            return _response(request, "UNKNOWN", result=result, error_code="ATTEMPT_NOT_FOUND")

        row = conn.execute(_ATTEMPT_SQL, (original_attempt_id,)).fetchone()
        if row is None or row["business_key"] != request["business_key"]:
            return _response(request, "UNKNOWN", result=result, error_code="ATTEMPT_NOT_FOUND")
        if row["outcome"] == "CONFIRMED_FAILURE":
            return _response(request, "RECONCILED_FAILURE", result=result)
        if row["effect_id"] is None or row["order_id"] is None:
            return _response(request, "UNKNOWN", result=result, error_code="EFFECT_NOT_FOUND")
        result.update(_refund_fields(row["order_id"], row["customer_id"], row["amount_paise"]))
        return _response(request, "RECONCILED_SUCCESS", result=result, effect_id=row["effect_id"])