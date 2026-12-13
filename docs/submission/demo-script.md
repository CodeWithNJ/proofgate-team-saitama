# Demo recording sequence

Record a fresh browser against the verified public build. Use one fixed seed, an empty synthetic session, and the same FIN-001 scenario in both modes. Warm up the backend before recording. Target 2:45 and confirm the final exported file is under three minutes.

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:20 | Mission Control and the selected FIN-001 seed | “A timeout can hide a committed refund. We run the same synthetic refund case twice and check the ledger.” |
| 0:20–1:05 | Start raw replay, open trace and SQLite diff | “Here is the lost response and the repeat request. The SQLite evidence records [observed additions and scope violation]. The raw verdict is [observed verdict].” |
| 1:05–1:55 | Start protected replay at the same seed, expand reconciliation | “The protected path uses scoped verification. This write's response is unknown after the fault. An exact-attempt lookup reconciles the committed result before confirmation.” |
| 1:55–2:25 | Compare raw and protected evidence and show permitted refund | “The protected diff shows [observed legitimate rows] and [observed duplicate or unauthorized rows]. The run verdict is [observed verdict].” |
| 2:25–2:45 | Show the public repository and verified live link | “The trace and committed SQLite state provide reproducible evidence for this case.” |

Replace the bracketed details using the captured report. Crop or rerun if any token, personal data or provider credentials appear. Explain any demo delay honestly. If verification fails, stop the take and retain the actual failure in the release record.
