# ProofGate regression

Run the FIN-001 release check from the repository root with a running ProofGate backend. It creates one synthetic session and two independent runs over the public API, fetches persisted events and SQLite evidence, then prints a JSON report.

PowerShell

```powershell
$env:PYTHONPATH = 'backend'
& .\.venv\Scripts\python.exe -m proofgate.regression --base-url http://127.0.0.1:8000
```

POSIX shell

```bash
PYTHONPATH=backend python -m proofgate.regression --base-url http://127.0.0.1:8000
```

The exit code is 0 for a verified comparison, 1 when complete evidence fails the comparison, and 2 for inconclusive or unavailable evidence. A verified comparison requires raw BLOCKED with wrong-owner and duplicate ledger effects, protected VERIFIED with one legitimate refund, matched starting snapshots, and exact-attempt reconciliation for the protected commit whose response was lost.

Redirect the JSON to a named local file when preserving evidence. The report identifies replay provenance and uses the actual API snapshots, diffs, events, and measured firewall decision latency. The reported unauthorized or excess paise refers to committed simulated refunds. Prevented duplicates count a deduplication decision linked by business key and matching refund identity to an earlier reconciled ledger effect. Empty latency samples produce null percentiles.

P1 still requires prompt-patched runs, cross-domain and 50-case benchmark execution, CI export, and the broader aggregate metrics in BENCHMARK_SPEC.md.