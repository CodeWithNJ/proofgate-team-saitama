# ProofGate

ProofGate helps developers test whether AI agents preserve transaction integrity when a tool response is lost or a customer repeats a request. Its first scenario, FIN-001, replays a synthetic refund case through a FastAPI service, a SQLite business store, and a Next.js dashboard.

Mission Control shows the run events, firewall decisions, and actual database changes for raw and protected replay on the same case and seed. The protected run uses scoped verification, an atomic refund transaction, and a lookup of the original attempt after response loss. All fixtures are synthetic. [Current evidence and release status](PROJECT_STATUS.md)

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements-dev.txt
python -m uvicorn proofgate.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

On Windows, run `.\.venv\Scripts\python.exe` for the install and Uvicorn commands. In a second terminal, run the frontend and open [Mission Control](http://localhost:3000).

```bash
cd frontend
npm ci
npm run dev
```

Run `python -m pytest -q` from the repository root. For a frontend compile check, run `npm run typecheck` and `npm run build` in `frontend`. FIN-001 replay runs with no model credentials.

[Deployment runbook](DEPLOYMENT.md) · [REST API](API_CONTRACT.md) · [OpenAPI](contracts/openapi.json) · [Pod ownership](TASK_ALLOCATION.md)
