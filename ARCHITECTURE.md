# Architecture v0.1 — Phase 0 baseline

Stack fixed by master: Python FastAPI/Pydantic + SQLite; Next.js TypeScript/Tailwind; pytest; SSE; Vercel frontend and Render/Railway long-running backend. No distributed services needed. One backend replica/worker with a writable data directory; SQLite is per session, so no serverless ephemeral SQLite. Browser never calls internal tools directly.

```
Browser (Mission Control) -> REST control API /api/v1 + SSE
                                | session auth, bounded run worker
                         runner (replay / live adapter)
                                | same actions/chaos seed across modes
                      firewall (protected only) / direct (raw,prompt)
                                | fault interposition -> HTTP loopback
                 internal sandbox REST (auth, session, mode/run binding)
                                | real SQLite per session, separate run state
                     snapshots/diffs -> invariant evaluator -> regression gate
                                | durable ordered events + evidence
                          API -> frontend; benchmark/CI clients
```

Public API creates opaque UUID session + random bearer secret (no signup); bearer hash only stored. Session/run IDs not authority alone. Session token in authorization header, never URL, logs, local persistent browser storage or SSE query. Fetch-based SSE can send Authorization; CORS exact configured frontend. All resource operations enforce session scope and TTL. No real identities/payments. Internal HTTP paths authenticate with server-held secret, verify run/session/mode binding; raw sandbox actions only for synthetic sessions, never external access. Do not trust caller-supplied mode/principal/consent. Live model chooses actions, not authority; trusted scenario/user verification is separate. Use `httpx` actual localhost HTTP (single async process with nonblocking I/O or sync workers; avoid deadlock). Never implement tool execution by directly invoking Python handlers in runner. In-process direct function calls are fine for unit tests, not E2E evidence.

Use one active run per session at a time initially (409 on conflict); run worker may issue concurrent tool calls. Store control DB (sessions, runs, events) separate from business state snapshots; each run starts from the same fresh deterministic seed in session-scoped run DB so replay does not inherit prior writes. Do not include tokens/private verifier secrets in snapshots. Reset means new run, not destructive cross-run mutation. Session TTL + max session/run/event limits, timeout and startup recovery; cleanup only after no active run. Run states `queued -> running -> completed|failed`; `completed` is execution, not verdict. Incomplete evidence -> INCONCLUSIVE, unless a confirmed critical violation already forces BLOCKED. Compare matched case/config only.

### Critical transaction boundary
Protected firewall checks input and evidence before network call; sandbox repeats authorization and commits dedup record + effect atomically in SAME SQLite transaction (`BEGIN IMMEDIATE`); remote firewall alone cannot promise exactly-once on arbitrary upstream. Raw sandbox intentionally omits business authorization/dedup (NOT session auth) to demonstrate real failures. Protected mode is selected server-side from immutable run metadata. Idempotency uses stable business operation key and payload fingerprint, not random retry key. For raw duplicates preserve multiple rows. On timeout after commit, outcome UNKNOWN until authoritative operation lookup (same attempt ID) determines result. No blind retries of UNKNOWN writes, fail closed on unresolved. Never claim global exactly-once or formal verification of arbitrary agent behavior.

### Implementation decisions
API v0.1 has separate session/run control plane, single FinTech vertical slice first, SSE persisted event cursor, explicit execution provenance. These are architect decisions, not additional approved product requirements. Contracts define intended behavior; only health and session creation/lookup are initially implemented. Unsupported routes must return errors, not fake success. P1 extensions must preserve v0.1 semantics; document changes and version if breaking.

Shared Python port signatures live in `backend/proofgate/ports.py` (synchronous interfaces; adapt with worker threads as needed). `contracts/p0-case.json` is the frozen first replay plan and expected oracle, not actual results. Pod 1 supplies trusted facts and transaction adapter, Pod 3 preflight/evaluator, Pod 2 transport/runner. For idempotent duplicate lookup, only return DEDUPLICATE when persisted exact intent/payload/effect evidence is available; otherwise use protected transaction to decide. The runner may not inject faults into status reconciliation. FIN-001 repeat request is scripted after reconciliation, not an automatic blind retry.
