# Six pods and integration order

All branches start from Phase 0 main commit; one worktree per pod, one reviewer not the author if available. Read AGENTS.md and your exact `docs/pods/pod-*.md` prompt. All six branch refs prepared locally; no external agent launched. Architecture owns shared contracts, schema generation, and PROJECT_STATUS.md. P1/P2 are sequenced, not canceled.

| Pod | Branch | Owned paths | Start condition |
|---|---|---|---|
| 1 Sandbox | pod/1-sandbox | backend/proofgate/sandbox/, tests/pod1/ | contracts baseline |
| 2 Chaos/runner | pod/2-chaos | backend/proofgate/chaos/, backend/proofgate/runner/, tests/pod2/ | contracts; unit test against explicit fake transport, real HTTP E2E after Pod 1 |
| 3 Firewall/invariants | pod/3-firewall | backend/proofgate/firewall/, backend/proofgate/invariants/, tests/pod3/ | contracts; coordinate transactional adapter with Pod 1 before integration |
| 4 Regression/benchmark | pod/4-regression | backend/proofgate/regression/, benchmarks/, tests/pod4/ | contracts; actual runner after Pods 1–3 |
| 5 Mission Control | pod/5-ui | frontend/ except generated contracts.ts, tests/pod5/ | contracts; UI states first, actual live API after integration |
| 6 Deploy/QA | pod/6-deploy | ops/, docs/submission/, tests/pod6/ | baseline now; actual cloud deployment after integrated/security gate |

All six can prepare immediately. Actual dispatch is blocked by lack of callable coding-agent execution tool; use external coding agents with these prompts. Shared `backend/proofgate/main.py` and `contracts/` are integration-owned: pods implement router factories/adapters in their directories and provide explicit registration lines; integration owner wires them. Do not write mutually conflicting main.py edits. Dependencies on unmerged code use contracts/test doubles clearly labeled unit-only, never fabricated public data. No pod claims a green integrated build from mocks.

## Merge checkpoints
1. Pod 1 router/store + real HTTP/SQLite tests; approve raw synthetic boundaries. Pod 3 review the atomic transaction interface with Pod 1, then merge; Pod 2 review fault semantics and wire runner. Architecture integrates main API routes and validates contract. Pod 4 integrates regression, Pod 5 real frontend. Pod 6 independent review, run public smoke after deploy. Review each diff (`git diff main...pod/...`), run relevant tests and full pytest, then merge in order 1,3,2,4,5,6, resolving contract conflicts explicitly. Never merge unreviewed insecure BYO. Baseline test output is not runtime firewall evidence.
2. E2E gate: same synthetic case, raw shows actual unauthorized/duplicate effect and BLOCKED; protected prevents unauthorized/duplicate effect, reconciles lost commit, exactly one valid refund, VERIFIED only when evidence complete. Test concurrent duplicate retry, missing/revoked OTP, wrong customer/amount, timeout before and after commit, no success on unknown, cross-session isolation and valid path. Ensure SSE reconnect/terminal event and exact row diffs. Capture evidence in docs/evidence/.
3. Public deployment by 16:30 target, freeze 16:45. If behind, deploy verified P0 first; explicitly report missing P1/P2. No feature addition after freeze except blocking fixes. Prepare actual benchmark results/README/deck/video, then submit. Keep PROJECT_STATUS.md updated by integration lead.
