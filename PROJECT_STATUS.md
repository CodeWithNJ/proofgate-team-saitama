# ProofGate status

Windows baseline verified on 13 Dec 2026. The local repository, six existing worktrees, and all seven GitHub branch refs were confirmed at Phase 0 commit `5e2e93e` before implementation. The earlier worktree initialization blocker is resolved. The audit began at 15:13 IST. Deployment target is 16:30 IST, feature freeze is 16:45 IST, internal submission is 17:45 IST, and the organizer deadline is 18:00 IST.

## Development environment

- Git 2.45.2.windows.1 with Git Credential Manager configured. `git ls-remote --heads origin` returned `main` and all six `pod/*` refs. Codex CLI 0.177.3 is installed and the Codex session exposes coding subagents.
- Python 3.13.5, launcher 3.13.5, project-local pip 25.1.1, and SQLite 3.49.1. The installed Microsoft Store Python 3.12 executable returned access denied. Python 3.13 satisfied the declared dependencies without pin changes. WinGet was present as an alias but inaccessible. Available space at audit was approximately 63.7 GB on C: and 30.5 GB on E:.
- Node.js 22.17.0, npm 10.9.2, and Next.js 16.5.1. The baseline had no lockfile. `npm install --no-fund --no-audit` added 51 packages in Pod 5 and generated a lockfile for that branch to review. The ignored frontend `.env.local` sets only `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`.
- Shared backend test interpreter is `E:\proofgate-team-saitama\.venv\Scripts\python.exe`. Each worktree uses its own test/runtime SQLite directory. Loopback development uses backend port 8000 and frontend port 3000.

## Local verification

Run backend commands from the main checkout and frontend commands from the Pod 5 `frontend` directory.

| Command | Observed result |
|---|---|
| `python -m venv .venv` and `.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt` | Installed FastAPI 0.128.2, Pydantic 2.13.5, Uvicorn 0.48.0, HTTPX 0.28.1, pytest 9.0.2, and jsonschema 4.26.0. Registry access required network-enabled execution. |
| `.\.venv\Scripts\python.exe -m pip check` | `No broken requirements found.` Imports succeeded and SQLite `select 42` returned `(42,)`. |
| `.\.venv\Scripts\python.exe -m pytest -q` | Initial run had 6 passes and a contract generation failure caused by Windows CRLF translation. With UTF-8/LF made explicit in the generator, all 7 tests passed in 14.47 s. Generated contract content is byte-identical to the baseline. |
| `.\.venv\Scripts\python.exe -m uvicorn proofgate.main:app --app-dir backend --host 127.0.0.1 --port 8000` | Uvicorn started with `PROOFGATE_DATA_DIR=.data/baseline-smoke` and allowed origin `http://localhost:3000`. The real TCP tests exercised health, session validation, bearer scope, expiry, atomic session cap, hash-only SQLite persistence, and CORS. |
| `npm run typecheck -- --incremental false` and `npm run build` | TypeScript succeeded and Next.js 16.5.1 compiled and prerendered `/`. Next.js added its development type output to the Pod 5 `tsconfig.json`. |
| `node .\node_modules\next\dist\bin\next start --hostname 127.0.0.1 --port 3000` | In the browser, Mission Control rendered. Checking the backend showed `Backend ok · contract 0.1.0`. Creating a synthetic session showed `Session created on backend` and a FinTech session ID. |

## Remaining gates

- Phase 0 serves health and session create/get. Run control, sandbox tools, firewall, reconciliation, regression, SSE and the evidence UI require the six pod implementations and integration.
- Integrate in order 1, 3, 2, 4, 5, 6. Release requires real matched FIN-001 HTTP/SQLite evidence, a protected legitimate refund, atomic deduplication, bounded resource cleanup, and security review. No independent review or cloud deployment had been performed at this checkpoint.
- P1 and P2 remain tracked in [PROJECT_SPEC.md](PROJECT_SPEC.md). No benchmark, live inference, BYO, or protocol compatibility result has been measured.
- The [official participant guidelines](https://rackitup.karmaenterprises.tech/RackItUp-2026-Participant-Guidelines.pdf) confirm submission on Unstop, a public repository, a working deployment through Demo Day on 20 Dec, a video up to three minutes, and a presentation of up to ten slides using the official template.
