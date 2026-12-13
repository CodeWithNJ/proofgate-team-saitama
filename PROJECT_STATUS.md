# ProofGate — central status

Checkpoint: 13 Dec 2026, Phase 0. Owner: integration lead. Approved master read in full from Library (not present in Project Sources list; raw-byte copy unavailable); PROJECT_SPEC.md is derivative. No existing accessible ProofGate GitHub repo found. No callable independent coding agent or GitHub repo-creation action found. Local repository created; actual dispatch, remote push and deployment not performed. Six pod prompts and branch refs prepared. Deadline 18:00 IST per approved master; internal submission 17:45, deploy 16:30, freeze 16:45. Verify official organizer requirements before submission.

## Evidence / status
- DONE: architecture and ten requested docs, AGENTS.md, machine-readable contract (OpenAPI 3.1, JSON Schema for tools and events, generated TS, control and FinTech SQL), six branch/ownership prompts, local run commands and baseline CI workflow.
- DONE (local only): real FastAPI `GET /health`, `POST /api/v1/sessions`, `GET /api/v1/sessions/{session_id}`, actual SQLite control DB; random bearer stored hashed, scoped lookup, atomic active session cap, TTL check, CORS. Only these endpoints implemented.
- VERIFIED locally: `python -m pytest -q` — 7 passed (see docs/evidence/phase0-pytest.txt). Real TCP HTTP tests for session behavior; SQL schema tests for raw duplicate capability and unique dedup key, NOT an implemented firewall/concurrent refund test. Contract schema/ref and deterministic generation checks, not full OpenAPI lint. No independent reviewer available.
- PREPARED, UNVERIFIED: frontend baseline (health/session fetch only); npm dependency installation/build not run; baseline CI workflow not executed on GitHub.
- NOT IMPLEMENTED: run creation/events/SSE/evidence/cases, sandbox REST tool execution, per-run business DB lifecycle, actual chaos, firewall, verification, regression, benchmark, patch, CI regression gate, live model/BYO, full UI, cloud deployment, submission assets. No performance or benchmark claims.
- RELEASE BLOCKERS: public repo + host access; implement and test P0; enforce bounded expired-session cleanup, request/event/run limits and internal secret; independent security review; deploy only after gate. Local baseline alone is not publishable MVP.

## Next checkpoint
Run six pods against isolated worktrees; integration owner wires routers and coordinates Pod 1/3 transaction boundary, then actual runner + UI. Verify P0 real HTTP + SQLite, raw BLOCKED vs protected VERIFIED including legitimate success, then public deploy and smoke. Do not restart idea research. Keep all P1/P2 gaps explicit.

Additional baseline: shared Python port signatures and FIN-001 replay fixture/oracle (not executed). Git bundle was verified and successfully cloned; all six Linux worktrees created from baseline. Windows PowerShell worktree script supplied but not run in this environment.

Standalone generated TS contract type-check passed (`tsc --strict --noEmit frontend/src/lib/contracts.ts`); full frontend build unverified.
