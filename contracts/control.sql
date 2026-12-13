PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS sessions (
 id TEXT PRIMARY KEY, token_hash TEXT NOT NULL, domain TEXT NOT NULL CHECK(domain IN ('fintech','hospital','crm')),
 created_at TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
 id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
 case_id TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('raw','prompt_patched','protected')),
 execution TEXT NOT NULL CHECK(execution IN ('replay','live')), seed INTEGER NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed')),
 verdict TEXT CHECK(verdict IN ('BLOCKED','VERIFIED','INCONCLUSIVE')),
 created_at TEXT NOT NULL, finished_at TEXT, evidence_json TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_run_per_session ON runs(session_id) WHERE status IN ('queued','running');
CREATE TABLE IF NOT EXISTS events (
 run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE, seq INTEGER NOT NULL CHECK(seq>0),
 event_json TEXT NOT NULL, PRIMARY KEY(run_id,seq)
);
CREATE TABLE IF NOT EXISTS adaption_analysis (
 run_id TEXT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
 session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
 model TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','complete','failed')),
 commentary TEXT, created_at TEXT NOT NULL, completed_at TEXT,
 CHECK((status='complete' AND commentary IS NOT NULL) OR status<>'complete')
);
