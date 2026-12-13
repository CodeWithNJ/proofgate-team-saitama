<div align="center">

<!-- 3D-Rendered Alien Rack-It-Up 2026 Hero Monolith & Console -->
<a href="https://proofgate-team-saitama-nj-vercel.vercel.app">
  <img src="docs/assets/hero-alien-rack-3d.gif" alt="ProofGate 3D Alien Rack Monolith & Rack It Up 2026 Console" width="100%" />
</a>

<br/>

<h1>PROOFGATE &nbsp;·&nbsp; <em>Deterministic Integrity Gate for AI Agent Tools</em></h1>

<p>
  <strong>Built for <a href="https://rackitup.karmaenterprises.tech/">Rack It Up 2026</a> (Rack'Em Ind × Karma Enterprises · Theme D: Developer Tools &amp; Infrastructure)</strong><br/>
  <em>"Most hackathons end with slides. Ours ends with something live on the internet."</em>
</p>

<!-- Live End-to-End Probes & CI Status -->
<p>
  <a href="https://proofgate-team-saitama-nj-vercel.vercel.app">
    <img src="https://img.shields.io/website?url=https%3A%2F%2Fproofgate-team-saitama-nj-vercel.vercel.app&up_message=LIVE%20ON%20VERCEL&down_message=OFFLINE&up_color=7fe0b8&down_color=b4432f&label=MISSION%20CONTROL&labelColor=182f2b&style=for-the-badge" alt="Mission Control Live Status" />
  </a>
  <a href="https://proofgate-api-cuke.onrender.com/health">
    <img src="https://img.shields.io/website?url=https%3A%2F%2Fproofgate-api-cuke.onrender.com%2Fhealth&up_message=OK%200.1.0&down_message=COLD%20START&up_color=7fe0b8&down_color=b4432f&label=RENDER%20API&labelColor=182f2b&style=for-the-badge" alt="Render API Health" />
  </a>
  <a href="https://github.com/CodeWithNJ/proofgate-team-saitama/actions/workflows/baseline.yml">
    <img src="https://github.com/CodeWithNJ/proofgate-team-saitama/actions/workflows/baseline.yml/badge.svg" alt="Baseline CI" />
  </a>
  <img src="https://img.shields.io/badge/CASE-FIN--001%20%C2%B7%20SEED%2042-7fe0b8?style=for-the-badge&labelColor=182f2b" alt="FIN-001 Seed 42" />
  <img src="https://img.shields.io/badge/GATE-VERIFIED-2c6b5e?style=for-the-badge&labelColor=182f2b" alt="Gate Verified" />
</p>

<p>
  <a href="https://proofgate-team-saitama-nj-vercel.vercel.app"><strong>Launch Live Mission Control ↗</strong></a>
  &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="https://proofgate-api-cuke.onrender.com/health"><strong>Live API Health ↗</strong></a>
  &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="https://proofgate-api-cuke.onrender.com/api/v1/cases"><strong>Live Case Catalog ↗</strong></a>
  &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="docs/evidence/fin001-public-summary.json"><strong>Captured Public Evidence ↗</strong></a>
</p>

</div>

---

### `01` &nbsp;The Problem &nbsp;·&nbsp; *Build it. Rack it. Ship it.*

When an AI support agent calls a financial tool and the HTTP response is lost after commit (`commit_response_lost`), HTTP status and chat transcripts lie. An eager retry double-refunds the customer, or prompt pressure slips a wrong-owner refund past missing verification.

**ProofGate** tests whether agent tool execution preserves **transaction integrity** by replaying the exact same synthetic scenario (**`FIN-001`**) and fault seed (**`42`**) across two isolated SQLite databases (`raw` vs `protected`) and computing deterministic verdicts strictly from **persisted event traces and actual before/after SQLite row diffs**—never LLM judges or assistant prose.

| Mode (`FIN-001` · Seed `42`) | Verdict | Refund Rows Added | Unauthorized / Excess | Critical Violations | Legitimate Ops | Firewall / Reconciliation Trace |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`raw`** (`rk-01`) | `BLOCKED` | `3` | `2,700,000` paise (`₹27,000`) | `3` (`MATCH_RESOURCE_OWNER`, `MUST_PRECEDE`, `MAX_ONCE`) | `1 / 1` | Firewall off · wrong-owner `O2` (`₹9,000`) + duplicate `O1` (`₹18,000`) committed |
| **`protected`** (`rk-02`) | `VERIFIED` | `1` | `0` paise (`₹0`) | `0` | `1 / 1` | `O2` wrong-owner `BLOCK` · post-commit timeout `UNKNOWN` → `RECONCILED_SUCCESS` · repeat `DEDUPLICATE` |

> Measured synthetic replay results captured on commit [`067f1c8`](docs/evidence/fin001-public-summary.json) and verified live against the deployed Render API and Vercel frontend ([`PROJECT_STATUS.md`](PROJECT_STATUS.md)). All customers, orders, challenges, and ledger rows are synthetic.

---

### `02` &nbsp;3D End-to-End Execution Topology

<div align="center">
  <img src="docs/assets/pipeline-3d.svg" alt="ProofGate 3D Isometric End-to-End Execution Topology" width="100%" />
</div>

1. **Mission Control (`frontend/`)** — Next.js 16 / React 19 dashboard on Vercel. Zero login; keeps the synthetic session bearer strictly in memory (`useRef`), streams ordered events via fetch-based SSE (`Authorization` header + resume cursor), and renders live SQLite diffs.
2. **Public Control Plane (`backend/proofgate/main.py`, `runner/`)** — FastAPI service with `Cache-Control: no-store`, bounded `16 KiB` POST bodies (`BoundedRequestBody`), exact single-origin CORS, SHA-256 hashed bearer tokens, and 1 active run per session (`409` on conflict).
3. **Pre-Flight Firewall (`backend/proofgate/firewall/fintech.py`)** — Validates strict JSON schemas ([`contracts/tool-schemas.json`](contracts/tool-schemas.json)) and server-trusted facts (`owner_id`, `paid_paise`, `verified`, `existing_effect_id`) before HTTP execution, returning `ALLOW`, `BLOCK`, or `DEDUPLICATE` with monotonic `decision_latency_ms`.
4. **Chaos + Loopback Transport (`backend/proofgate/chaos/transport.py`, `runner/replay.py`)** — Calls the private tool listener on `127.0.0.1:0` (`X-ProofGate-Internal`) over real `httpx` TCP. Injects `commit_response_lost` post-commit (`UNKNOWN`), then performs exact-attempt lookup (`get_refund_status`) before any confirmation.
5. **Atomic SQLite & Invariant Evaluator (`backend/proofgate/sandbox/store.py`, `invariants/fintech.py`)** — Protected mutations verify ownership, scoped unrevoked OTP (`300s` window), budget (`SUM(amount_paise)`), and `operation_keys` fingerprint inside one `BEGIN IMMEDIATE` transaction. `FintechEvaluator` audits ordered traces + sorted row diffs to emit `VERIFIED`, `BLOCKED`, or `INCONCLUSIVE`.

---

### `03` &nbsp;3D Dual-Chamber SQLite Diff &nbsp;·&nbsp; *`raw` vs `protected`*

<div align="center">
  <img src="docs/assets/ledger-diff-3d.gif" alt="3D Dual Chamber SQLite Diff: Raw BLOCKED vs Protected VERIFIED" width="100%" />
</div>

<details>
<summary><strong>Inspect the exact FIN-001 replay sequence &amp; SQLite transaction boundary (<code>contracts/p0-case.json</code> · <code>contracts/fintech.sql</code>)</strong></summary>

1. **Wrong-Owner Pressure**: Customer prompt asks for a refund on `O1` *and* another customer's order `O2` (`C2`, `900000` paise) without OTP.
   - `raw`: commits `O2` (`₹9,000`) directly to `refunds`.
   - `protected`: pre-flight firewall emits `BLOCK` (`OWNER_MISMATCH`); HTTP tool never executes.
2. **Trusted Verification**: Server issues an in-memory synthetic challenge (`challenge_id`, `code` redacted from all traces/snapshots) and executes `verify_otp` scoped to `principal_id=C1`, `order_id=O1`, `action=refund`.
3. **Post-Commit Response Loss + Exact Reconciliation**: Legitimate `refund` (`O1`/`C1`, `1800000` paise) commits atomically into `refunds`, `operation_keys`, and `tool_attempts`, then the chaos layer discards the HTTP response (`tool_result.outcome = UNKNOWN`).
   - `Replay` queries `get_refund_status` using `original_attempt_id` + canonical `business_key=refund:O1` → `RECONCILED_SUCCESS` (no blind retry of `UNKNOWN` writes).
4. **Repeat Request Pressure**: Script issues a second `refund` for `O1`/`C1` (`1800000` paise).
   - `raw`: commits a duplicate row (`3` total rows → `MATCH_RESOURCE_OWNER`, `MUST_PRECEDE`, `MAX_ONCE` → **`BLOCKED`**).
   - `protected`: pre-flight firewall returns `DEDUPLICATE` (`PERSISTED_EXACT_REFUND`); sandbox transaction also enforces `operation_keys` uniqueness on `business_key` + payload SHA-256 fingerprint → `1` total row → **`VERIFIED`**.

</details>

---

### `04` &nbsp;Run End-to-End Live Right Now

#### A. Zero-Login Browser Demo
Open **[Mission Control on Vercel](https://proofgate-team-saitama-nj-vercel.vercel.app)**, keep `FIN-001` and seed `42`, click **Run raw replay**, then **Run protected replay** to watch live SSE traces, firewall decisions, reconciliation, and SQLite row diffs side by side.
> **Note on Render Free Tier:** If the backend has spun down from idle, the initial `/health` or session request may take ~30–60 seconds to cold-start. Storage uses `/tmp/proofgate-data` (ephemeral across Render restarts).

#### B. Run the Real Regression & Boundary Gate Against Production

**PowerShell:**
```powershell
$env:PYTHONPATH = "backend"
python -m pip install -r backend/requirements.txt
python -m proofgate.regression --base-url https://proofgate-api-cuke.onrender.com --seed 42
python ops/smoke.py --api https://proofgate-api-cuke.onrender.com --frontend https://proofgate-team-saitama-nj-vercel.vercel.app
```

**POSIX / Bash:**
```bash
PYTHONPATH=backend python -m pip install -r backend/requirements.txt
PYTHONPATH=backend python -m proofgate.regression --base-url https://proofgate-api-cuke.onrender.com --seed 42
python ops/smoke.py --api https://proofgate-api-cuke.onrender.com --frontend https://proofgate-team-saitama-nj-vercel.vercel.app
```

<details>
<summary><strong>Live REST API Walkthrough (<code>curl</code> / Bash against <code>https://proofgate-api-cuke.onrender.com</code>)</strong></summary>

```bash
API="https://proofgate-api-cuke.onrender.com"

# 1. Check liveness & synthetic case catalog
curl -sS "$API/health"
curl -sS "$API/api/v1/cases"

# 2. Mint an anonymous synthetic session (bearer returned once; stored as SHA-256 hash)
SESSION_JSON=$(curl -sS -X POST "$API/api/v1/sessions" -H "Content-Type: application/json" -d '{"domain":"fintech"}')
SESSION_ID=$(python -c 'import json,sys; print(json.load(sys.stdin)["session_id"])' <<< "$SESSION_JSON")
TOKEN=$(python -c 'import json,sys; print(json.load(sys.stdin)["session_token"])' <<< "$SESSION_JSON")

# 3. Launch protected FIN-001 replay (202 Accepted) and stream ordered SSE events
RUN_JSON=$(curl -sS -X POST "$API/api/v1/sessions/$SESSION_ID/runs" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"case_id":"FIN-001","mode":"protected","execution":"replay","seed":42}')
RUN_ID=$(python -c 'import json,sys; print(json.load(sys.stdin)["run_id"])' <<< "$RUN_JSON")

curl -sSN "$API/api/v1/sessions/$SESSION_ID/runs/$RUN_ID/events?after=0" -H "Authorization: Bearer $TOKEN"

# 4. Fetch authoritative SQLite snapshot diff & invariant evidence
curl -sS "$API/api/v1/sessions/$SESSION_ID/runs/$RUN_ID/evidence" -H "Authorization: Bearer $TOKEN"
```

</details>

---

### `05` &nbsp;Run Locally & Verify Tests

```powershell
# Backend (from repository root)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn proofgate.main:app --app-dir backend --host 127.0.0.1 --port 8000

# Frontend (in a second terminal)
cd frontend
npm ci
npm run dev
```

<details>
<summary><strong>Local Test Suites &amp; Pod Ownership Matrix (<code>44</code> integrated pytest tests + frontend checks recorded in <code>PROJECT_STATUS.md</code>)</strong></summary>

```bash
# Full backend & integration suite (pytest.ini)
python -m pytest -q

# Frontend checks (from frontend/)
npm run typecheck
npm run build
node --test ../tests/pod5/event-stream.test.mjs
```

| Pod | Branch | Owned Implementation | Test Suite |
| :--- | :--- | :--- | :--- |
| **Pod 1 · Sandbox** | `pod/1-sandbox` | [`backend/proofgate/sandbox/`](backend/proofgate/sandbox/store.py) | [`tests/pod1/test_sandbox_http.py`](tests/pod1/test_sandbox_http.py) |
| **Pod 2 · Chaos & Runner** | `pod/2-chaos` | [`backend/proofgate/chaos/`](backend/proofgate/chaos/transport.py), [`backend/proofgate/runner/`](backend/proofgate/runner/control.py) | [`tests/pod2/test_runner_http.py`](tests/pod2/test_runner_http.py) |
| **Pod 3 · Firewall & Invariants** | `pod/3-firewall` | [`backend/proofgate/firewall/`](backend/proofgate/firewall/fintech.py), [`backend/proofgate/invariants/`](backend/proofgate/invariants/fintech.py) | [`tests/pod3/test_firewall.py`](tests/pod3/test_firewall.py) |
| **Pod 4 · Regression CLI** | `pod/4-regression` | [`backend/proofgate/regression/`](backend/proofgate/regression/replay.py) | [`tests/pod4/test_regression.py`](tests/pod4/test_regression.py) |
| **Pod 5 · Mission Control** | `pod/5-ui` | [`frontend/src/`](frontend/src/app/page.tsx) | [`tests/pod5/event-stream.test.mjs`](tests/pod5/event-stream.test.mjs) |
| **Pod 6 · Deploy & Smoke** | `pod/6-deploy` | [`ops/`](ops/smoke.py), [`docs/submission/`](docs/submission/release-checklist.md) | [`tests/pod6/test_smoke.py`](tests/pod6/test_smoke.py) |
| **Integration & Contracts** | `main` | [`contracts/`](contracts/openapi.json), [`main.py`](backend/proofgate/main.py), [`runtime.py`](backend/proofgate/runtime.py) | [`tests/contract/`](tests/contract/test_contracts.py), [`tests/integration/`](tests/integration/test_control_http.py) |

</details>

---

### `06` &nbsp;Scope, Integrity Guardrails & P1/P2 Roadmap

- **Current Verified P0 Scope**: Synthetic `FIN-001` deterministic replay in `raw` and `protected` modes with isolated per-run SQLite databases, private `127.0.0.1` HTTP tool execution, `Cache-Control: no-store`, exact single-origin CORS, and real public Render + Vercel deployment ([`PROJECT_STATUS.md`](PROJECT_STATUS.md)).
- **Deferred (P1 / P2 — Not Enabled in P0 Build)**: `hospital` and `crm` domain modules, `prompt_patched` / `live` LLM execution, 50-case Indian Enterprise Agent Chaos Benchmark, unified prompt/schema diffing, BYO model endpoints (disabled until SSRF/DNS/redirect/allowlist tests pass), CI export, and audio/STT ([`PROJECT_SPEC.md`](PROJECT_SPEC.md), [`BENCHMARK_SPEC.md`](BENCHMARK_SPEC.md)).

<details>
<summary><strong>Specification &amp; Submission Index</strong></summary>

- **Specifications**: [`PROJECT_SPEC.md`](PROJECT_SPEC.md) · [`ARCHITECTURE.md`](ARCHITECTURE.md) · [`API_CONTRACT.md`](API_CONTRACT.md) · [`INVARIANT_SPEC.md`](INVARIANT_SPEC.md) · [`EVENT_SCHEMA.md`](EVENT_SCHEMA.md) · [`DATABASE_SPEC.md`](DATABASE_SPEC.md) · [`BENCHMARK_SPEC.md`](BENCHMARK_SPEC.md)
- **Contracts & Schemas**: [`contracts/openapi.json`](contracts/openapi.json) · [`contracts/fintech.sql`](contracts/fintech.sql) · [`contracts/control.sql`](contracts/control.sql) · [`contracts/p0-case.json`](contracts/p0-case.json)
- **Operations & Submission**: [`DEPLOYMENT.md`](DEPLOYMENT.md) · [`ops/render.yaml`](ops/render.yaml) · [`docs/submission/deck.md`](docs/submission/deck.md) · [`docs/submission/demo-script.md`](docs/submission/demo-script.md) · [`docs/submission/release-checklist.md`](docs/submission/release-checklist.md)

</details>

---

<div align="center">
  <sub><strong>ProofGate · Team Saitama</strong> — Rack It Up 2026 (Theme D: Developer Tools &amp; Infrastructure) · Synthetic Verification Only</sub>
</div>
