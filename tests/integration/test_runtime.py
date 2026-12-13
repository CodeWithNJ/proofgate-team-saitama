import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

from proofgate.runtime import expire_sessions


def test_cleanup_is_bounded_and_preserves_active_run_state(tmp_path):
    data_dir = tmp_path.resolve()
    control_path = data_dir / "control.sqlite"
    schema = Path(__file__).resolve().parents[2] / "contracts/control.sql"
    expired, next_expired, active = (str(uuid.uuid4()) for _ in range(3))
    with closing(sqlite3.connect(control_path, autocommit=True)) as connection:
        connection.executescript(schema.read_text(encoding="utf-8"))
        for sid, year in ((expired, 2000), (next_expired, 2001), (active, 1999)):
            connection.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
                (sid, "fixture-hash", "fintech", "1998-01-01T00:00:00+00:00", f"{year}-01-01T00:00:00+00:00"),
            )
            (data_dir / "sessions" / sid / "runs").mkdir(parents=True)
        connection.execute(
            """INSERT INTO runs (id, session_id, case_id, mode, execution, seed, status, created_at)
            VALUES (?, ?, 'FIN-001', 'raw', 'replay', 42, 'running', '1998-01-01T00:00:00+00:00')""",
            (str(uuid.uuid4()), active),
        )

        expire_sessions(control_path, data_dir, batch=1)

        assert {sid for (sid,) in connection.execute("SELECT id FROM sessions")} == {active, next_expired}
    assert {path.name for path in (data_dir / "sessions").iterdir()} == {active, next_expired}
