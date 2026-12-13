# ProofGate operations

## Release gate

Deploy the integrated P0 revision only after the full test suite and the local FIN-001 smoke pass. Have an independent reviewer sign off on the public and private route separation, run scopes, cleanup, and SQLite transaction boundary. Record the reviewed commit. Install only the declared Python dependencies. Keep BYO networking off.

## Render backend

Create a Blueprint from the reviewed branch in the approved Render workspace. In Blueprint Path, enter `ops/render.yaml`. Supply the final Vercel frontend origin in `PROOFGATE_ALLOWED_ORIGIN`, including `https://` and excluding a trailing slash. A Blueprint deploy creates the service, so submit it after the release gate. [Render Blueprints](https://render.com/docs/infrastructure-as-code)

For a manually configured service, use the following settings.

| Setting | Value |
| --- | --- |
| Service | Web Service, Python, reviewed commit on `main` |
| Root directory | Repository root |
| Build | `python -m pip install -r backend/requirements.txt` |
| Start | `python -m uvicorn proofgate.main:app --app-dir backend --host 0.0.0.0 --port "$PORT" --workers 1 --limit-concurrency 128` |
| Health check | `/health` |
| Compute | One instance, manual deploy |
| Runtime | `PYTHON_VERSION=3.13.5` |
| SQLite directory | `PROOFGATE_DATA_DIR=/tmp/proofgate-data` for the free demo |
| Browser origin | `PROOFGATE_ALLOWED_ORIGIN` set to the actual Vercel frontend origin |
| Limits | `PROOFGATE_MAX_SESSIONS=100`, `PROOFGATE_MAX_RUNS_PER_SESSION=10`, `PROOFGATE_SESSION_TTL_SECONDS=900` |

The Blueprint uses Render's Free web service. Its filesystem is cleared on spin-down, restart, or deploy, and the first request after idle may take about a minute. Start a fresh session after a cold start. With an approved persistent disk, mount it at runtime and set `PROOFGATE_DATA_DIR` to the mount path. Keep one instance and one worker in either setup. [Render Free limitations](https://render.com/docs/free) · [Persistent disks](https://render.com/docs/disks)

Session creation is anonymous. The global cap bounds storage, but traffic from one source can temporarily exhaust the 100 slots until sessions expire. On the approved provider, consider targeted edge rate limiting for POST /api/v1/sessions if supported and re-run smoke after any change.

The API opens a second, process-local listener for synthetic tools and generates its own internal credential. Only the public control-plane port is exposed by Render. Keep the data directory out of the repo and exclude backend credentials from every frontend setting.

## Vercel frontend

Import the reviewed GitHub repository into the intended Vercel team. Set the project Root Directory to `frontend`, Framework Preset to Next.js, install command to `npm ci`, and build command to `npm run build`. The production deployment must contain the same reviewed revision as Render. [Vercel monorepos](https://vercel.com/docs/monorepos)

Set production `NEXT_PUBLIC_API_BASE_URL` to the exact Render HTTPS origin with no trailing slash. Redeploy after changing this value so the client bundle uses it. The final Vercel origin must match the backend CORS setting. Reserve the project domain first, or coordinate updates before smoke testing. [Vercel environment variables](https://vercel.com/docs/environment-variables)

## Verify from outside the host

Use an interpreter that has the backend requirements. Start the backend and frontend from the integrated revision before local smoke. Set the local CORS origin to `http://localhost:3000` and the local frontend API origin to `http://127.0.0.1:8000` before building.

```powershell
python ops/smoke.py --api http://127.0.0.1:8000 --frontend http://localhost:3000
```

For public smoke, use the exact deployed HTTPS origins in the same command. Run against a warmed Render service after any idle period. The smoke checks frontend HTML, API health, CORS for an authenticated event-stream request, stray origins, session scope, cache headers, the POST cap, and absence of the internal API on the public listener. It then runs the FIN-001 CLI and returns its exit code. Healthy hosts without sufficient replay evidence fail the release gate.

```powershell
python ops/smoke.py --api $env:PROOFGATE_API_ORIGIN --frontend $env:PROOFGATE_FRONTEND_ORIGIN > fin001-smoke.json
```

Capture the command, stdout JSON and exit code with the tested commit and timestamp. Store evidence only after checking for credentials. Also open the production frontend in a fresh browser and run both modes to verify SSE rendering and the SQLite evidence views. Record the browser, both deployed URLs, and the observed verdicts. See the [submission and release checklist](../docs/submission/release-checklist.md).
