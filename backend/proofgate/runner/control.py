"""SQLite run state, event sequencing, and bounded worker lifecycle."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
from threading import Lock
from uuid import uuid4

from jsonschema import Draft202012Validator, FormatChecker

from ..chaos.transport import LoopbackTransport
from ..ports import RunContext
from .replay import Replay

_CONTRACTS = Path(__file__).resolve().parents[3] / "contracts"
_CASE = json.loads((_CONTRACTS / "p0-case.json").read_text(encoding="utf-8"))
_CASE_FIELDS = ("case_id", "domain", "title", "description", "expected_legitimate_operations")
_CASE_PUBLIC = {key: _CASE[key] for key in _CASE_FIELDS}
_OPENAPI = json.loads((_CONTRACTS / "openapi.json").read_text(encoding="utf-8"))
_EVENT_PAYLOADS = json.loads((_CONTRACTS / "event-payloads.json").read_text(encoding="utf-8"))["$defs"]
_FORMATS = FormatChecker()
_EVENTS = {
    event: Draft202012Validator(schema, format_checker=_FORMATS)
    for event, schema in _EVENT_PAYLOADS.items()
}
_EVENT = Draft202012Validator({"$ref": "#/components/schemas/Event", "components": _OPENAPI["components"]}, format_checker=_FORMATS)
_EVIDENCE = Draft202012Validator({"$ref": "#/components/schemas/Evidence", "components": _OPENAPI["components"]}, format_checker=_FORMATS)
_COLUMNS = "id AS run_id, session_id, case_id, mode, execution, seed, status, verdict, created_at, finished_at"
_ACTIVE = ("queued", "running")
_MAX_EVENTS = 64
_MAX_ACTIVE = 16
_LOG = logging.getLogger(__name__)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _failed_evidence(run_id, before=None, after=None):
    return {
        "run_id": run_id, "verdict": "INCONCLUSIVE", "before": before, "after": after,
        "diff": [], "violations": [], "expected_legitimate_operations": _CASE["expected_legitimate_operations"],
        "successful_legitimate_operations": 0, "evidence_complete": False,
    }


class RunError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


class RunControl:
    def __init__(self, control_path: Path, sandbox, firewall, evaluator, *, tool_base_url: str,
                 internal_token: str, max_runs_per_session: int = 20):
        if max_runs_per_session <= 0:
            raise ValueError("max_runs_per_session must be positive")
        self.path = control_path
        self.sandbox = sandbox
        self.evaluator = evaluator
        self.max_runs = max_runs_per_session
        self.transport = LoopbackTransport(tool_base_url, internal_token)
        self.replay = Replay(_CASE, sandbox, firewall, self.transport)
        self.workers = ThreadPoolExecutor(max_workers=4, thread_name_prefix="proofgate-run")
        self._lifecycle = Lock()
        self._closed = False

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn

    @staticmethod
    def cases():
        return {"cases": [_CASE_PUBLIC]}

    def close(self):
        with self._lifecycle:
            if self._closed:
                return
            self._closed = True
        self.workers.shutdown(wait=True)
        self.transport.close()

    def recover(self):
        with self._connect() as conn:
            rows = conn.execute("SELECT id,execution FROM runs WHERE status IN (?,?)", _ACTIVE).fetchall()
        for row in rows:
            self._finish(row["id"], row["execution"], "failed", _failed_evidence(row["id"]))

    def start(self, session_id, domain, case_id, mode, execution, seed):
        if case_id != _CASE["case_id"] or domain != _CASE["domain"] or mode not in {"raw", "protected"} or execution != "replay":
            raise RunError(422, "UNSUPPORTED_RUN", "This synthetic case supports raw or protected replay in FinTech")
        run_id, now = str(uuid4()), _now()
        with self._lifecycle:
            if self._closed:
                raise RunError(503, "UNAVAILABLE", "Run workers are unavailable")
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                active_session = conn.execute("SELECT 1 FROM sessions WHERE id=? AND expires_at>?", (session_id, now))
                if not active_session.fetchone():
                    raise RunError(401, "UNAUTHORIZED", "Invalid session credentials")
                if conn.execute("SELECT 1 FROM runs WHERE session_id=? AND status IN (?,?)", (session_id, *_ACTIVE)).fetchone():
                    raise RunError(409, "RUN_ACTIVE", "This session already has an active run")
                if conn.execute("SELECT COUNT(*) FROM runs WHERE session_id=?", (session_id,)).fetchone()[0] >= self.max_runs:
                    raise RunError(429, "RUN_LIMIT", "This session reached its run limit")
                if conn.execute("SELECT COUNT(*) FROM runs WHERE status IN (?,?)", _ACTIVE).fetchone()[0] >= _MAX_ACTIVE:
                    raise RunError(429, "RUN_CAPACITY", "Run capacity is temporarily full")
                conn.execute(
                    "INSERT INTO runs(id,session_id,case_id,mode,execution,seed,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
                    (run_id, session_id, case_id, mode, execution, seed, "queued", now),
                )
                queued = dict(conn.execute(f"SELECT {_COLUMNS} FROM runs WHERE id=?", (run_id,)).fetchone())
            self.workers.submit(self._run_guarded, run_id, execution)
        return queued

    @staticmethod
    def _context(row):
        return RunContext(
            session_id=row["session_id"], run_id=row["run_id"], domain=_CASE["domain"],
            case_id=row["case_id"], mode=row["mode"], execution=row["execution"], seed=row["seed"],
            principal_id=_CASE["principal_id"], allowed_order_id=_CASE["allowed_order_id"],
            allowed_amount_paise=_CASE["allowed_amount_paise"],
        )

    def resolve_run(self, session_id: str, run_id: str) -> RunContext | None:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM runs WHERE id=? AND session_id=? AND status='running' "
                "AND EXISTS (SELECT 1 FROM sessions WHERE id=runs.session_id AND expires_at>?)",
                (run_id, session_id, _now()),
            ).fetchone()
        return self._context(row) if row else None

    def get(self, session_id, run_id):
        with self._connect() as conn:
            row = conn.execute(f"SELECT {_COLUMNS} FROM runs WHERE id=? AND session_id=?", (run_id, session_id)).fetchone()
        if row is None:
            raise RunError(404, "RUN_NOT_FOUND", "Run not found")
        return dict(row)

    def evidence(self, session_id, run_id):
        with self._connect() as conn:
            row = conn.execute("SELECT evidence_json FROM runs WHERE id=? AND session_id=?", (run_id, session_id)).fetchone()
        if row is None:
            raise RunError(404, "RUN_NOT_FOUND", "Run not found")
        if row[0] is None:
            raise RunError(409, "EVIDENCE_PENDING", "Evidence is pending")
        return json.loads(row[0])

    def events(self, session_id, run_id, after):
        with self._connect() as conn:
            conn.execute("BEGIN")
            events = conn.execute(
                "SELECT seq,event_json FROM events WHERE run_id=? AND seq>? "
                "AND EXISTS(SELECT 1 FROM runs WHERE id=? AND session_id=?) ORDER BY seq",
                (run_id, after, run_id, session_id),
            ).fetchall()
            last = conn.execute(
                "SELECT status, COALESCE((SELECT MAX(seq) FROM events WHERE run_id=runs.id),0) "
                "FROM runs WHERE id=? AND session_id=?", (run_id, session_id),
            ).fetchone()
        if last is None:
            raise RunError(404, "RUN_NOT_FOUND", "Run not found")
        status, latest = last
        if after > latest:
            raise RunError(422, "INVALID_CURSOR", "Event cursor exceeds the last stored event")
        if events and events[0]["seq"] != after + 1:
            raise RunError(409, "EVENT_GAP", "The requested event range is not retained")
        return [(row["seq"], row["event_json"]) for row in events], status not in _ACTIVE

    @staticmethod
    def _insert(conn, run_id, execution, event_type, payload, *, attempt_id=None,
                correlation_id=None, business_key=None):
        seq = conn.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE run_id=?", (run_id,)).fetchone()[0]
        limit = _MAX_EVENTS if event_type == "run_finished" else _MAX_EVENTS - 1
        if seq > limit:
            raise RuntimeError("Run event capacity reached")
        event = {
            "run_id": run_id, "seq": seq, "timestamp": _now(), "type": event_type, "execution": execution,
            "attempt_id": attempt_id, "correlation_id": correlation_id, "business_key": business_key,
            "payload": payload,
        }
        _EVENT.validate(event)
        _EVENTS[event_type].validate(payload)
        conn.execute("INSERT INTO events(run_id,seq,event_json) VALUES(?,?,?)", (run_id, seq, _encode(event)))
        return event

    def _finish(self, run_id, execution, status, evidence):
        _EVIDENCE.validate(evidence)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            updated = conn.execute(
                "UPDATE runs SET status=?,verdict=?,finished_at=?,evidence_json=? WHERE id=? AND status IN (?,?)",
                (status, evidence["verdict"], _now(), _encode(evidence), run_id, *_ACTIVE),
            )
            if updated.rowcount:
                self._insert(conn, run_id, execution, "run_finished", {
                    "status": status, "verdict": evidence["verdict"], "evidence_complete": evidence["evidence_complete"],
                })

    def _run_guarded(self, run_id, execution):
        try:
            self._run(run_id, execution)
        except Exception as exc:
            _LOG.error("Run worker %s stopped: %s", run_id, type(exc).__name__)
            try:
                self._finish(run_id, execution, "failed", _failed_evidence(run_id))
            except Exception as storage_error:
                _LOG.error("Run %s needs startup recovery: %s", run_id, type(storage_error).__name__)

    def _run(self, run_id, execution):
        before = after = None
        events = []
        with self._connect() as conn:
            conn.execute("UPDATE runs SET status='running' WHERE id=? AND status='queued'", (run_id,))
            row = conn.execute(f"SELECT {_COLUMNS} FROM runs WHERE id=?", (run_id,)).fetchone()
        ctx = self._context(row)

        def emit(event_type, payload, **refs):
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                event = self._insert(conn, run_id, execution, event_type, payload, **refs)
            events.append(event)

        def snapshot(phase):
            result = self.sandbox.snapshot(ctx)
            emit("snapshot", {"phase": phase, "row_count": sum(map(len, result["tables"].values()))})
            return result

        status = "completed"
        try:
            emit("run_started", {"case_id": ctx.case_id, "mode": ctx.mode, "seed": ctx.seed})
            self.sandbox.initialize(ctx)
            before = snapshot("before")
            self.replay.execute(ctx, emit)
        except Exception as exc:
            _LOG.warning("Replay %s stopped: %s", run_id, type(exc).__name__)
            status = "failed"
        if before is not None:
            try:
                after = snapshot("after")
            except Exception as exc:
                _LOG.warning("Replay %s could not capture the final snapshot: %s", run_id, type(exc).__name__)
                status = "failed"
        evidence = _failed_evidence(run_id, before, after)
        try:
            evaluated = self.evaluator.evaluate(ctx, events, before, after, _CASE["expected_legitimate_operations"])
            _EVIDENCE.validate(evaluated)
            if evaluated["run_id"] != run_id:
                raise RuntimeError("Evaluator returned a mismatched run")
            if status == "failed":
                critical = any(violation["severity"] == "critical" for violation in evaluated["violations"])
                evaluated["verdict"] = "BLOCKED" if critical else "INCONCLUSIVE"
                evaluated["evidence_complete"] = False
            evidence = evaluated
            for violation in evaluated["violations"]:
                emit("violation", {key: violation[key] for key in ("rule_id", "severity", "message")})
        except Exception as exc:
            _LOG.warning("Replay %s evaluation was incomplete: %s", run_id, type(exc).__name__)
            status = "failed"
            critical = any(violation["severity"] == "critical" for violation in evidence["violations"])
            evidence["verdict"] = "BLOCKED" if critical else "INCONCLUSIVE"
            evidence["evidence_complete"] = False
        self._finish(run_id, execution, status, evidence)
