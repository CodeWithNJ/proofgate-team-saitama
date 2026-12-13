# ProofGate

Transaction integrity testing and runtime enforcement for AI agents. Phase 0 scaffolding: real health and session REST endpoints with SQLite control metadata; business sandbox, chaos runner, invariant evaluator, firewall, benchmark and full Mission Control are **not yet implemented**. See `PROJECT_STATUS.md` for evidence and next steps.

Local start and deployment instructions: [DEPLOYMENT.md](DEPLOYMENT.md). Contracts: [API_CONTRACT.md](API_CONTRACT.md), [OpenAPI](contracts/openapi.json). Agent ownership: [TASK_ALLOCATION.md](TASK_ALLOCATION.md). All fixtures synthetic. Do not expose raw demo tools publicly without completing isolation and QA gates.

```bash
python -m pip install -r backend/requirements-dev.txt
python -m pytest -q
python -m uvicorn proofgate.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Separate terminal: `cd frontend && npm install && npm run dev` (frontend dependency install/build not yet verified). No LLM key needed for baseline.
