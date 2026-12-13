# ProofGate submission deck content

Use slides 1–7 of the official Rack It Up 2026 template. Preserve its headers, logos and slide headings and remove the instructions slide. Replace all bracketed fields with confirmed information before exporting. [Organizer website and template](https://rackitup.karmaenterprises.tech/)

## 1. Team details

- Project name · ProofGate
- Team name · Team Saitama
- Team leader · [confirmed name]
- Team members · [confirmed names]
- Theme · Developer Tools & Infrastructure
- Sponsor track · [include only if confirmed]

## 2. Problem statement & existing solutions

- Indian support teams use agents to handle refunds and account operations. A checkout or tool timeout can hide a committed refund, and an eager retry can repeat it.
- FIN-001 uses a synthetic ₹18,000 order. It exercises a lost response, duplicate refund pressure and a separate wrong-customer request.
- HTTP status and chat transcripts can show a timeout or a reassuring reply while leaving the committed business state unknown. ProofGate checks the tool trace against the SQLite rows that changed.

## 3. Your solution

- Replay one synthetic case with the same seed against two fresh SQLite databases.
- Record raw tool calls, the injected lost response and the resulting row diffs.
- In protected mode, check ownership and scoped verification. Reconcile the write using its original attempt, and deduplicate at the SQLite transaction boundary.
- Derive the verdict from persisted tool events and SQLite evidence. A protected pass requires the legitimate refund to succeed.

## 4. Live demo

1. Open Mission Control and select FIN-001 and a seed.
2. Run raw replay. Inspect the SQLite diff, the trace and the observed verdict.
3. Run protected replay at the same seed. Inspect the scope decision, lost-response reconciliation and legitimate refund.
4. Switch between evidence views and show the observed reports side by side.

Place one or two captured screenshots in the template. Add the actual raw and protected verdicts and the corresponding refund-row counts only after the smoke passes. Enter the verified project URLs in the template's link fields.

- Live link · [verified public frontend]
- Code repository · [CodeWithNJ/proofgate-team-saitama](https://github.com/CodeWithNJ/proofgate-team-saitama)
- Demo video · [verified video URL, no more than three minutes]

## 5. Tech stack & partner tools

- Next.js and TypeScript for Mission Control.
- FastAPI and Pydantic for the control API. Scoped bearer sessions and authenticated SSE deliver ordered events.
- HTTPX calls a private loopback tool listener. SQLite holds each replay's business state and the committed operation records.
- Show the flow as Mission Control → control API → executor/firewall → private HTTP tools → SQLite → evidence.
- Add Render or Vercel as hosting only after verifying their deployed builds. Name a sponsor tool only if the team used it.

## 6. Feasibility, impact & conclusion

- Support-tool developers can compare a deterministic replay before and after a safeguard change.
- A single Python worker and per-run SQLite files keep the demo small. The release record lists the hosted storage and idle behavior.
- Extend the same evidence approach to hospital administration and CRM after the P0 gates pass. Evaluate broader benchmark and BYO coverage before publishing related claims.
- Close with “The demo verdict follows the committed refund and the evidence behind it.”

## 7. Thank you

Team Saitama · [verified live link] · [confirmed contact email]

## Evidence to fill before export

Keep the tested commit, seed, CLI smoke report and browser screenshots available for review. This deck draft uses the scenario description for its setup. Copy observed outcomes from the tested run, and keep the refund amount labeled synthetic. [FIN-001 fixture](../../contracts/p0-case.json)
