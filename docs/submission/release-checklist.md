# Release and submission checklist

## Before deploy

- [ ] Review the actual diff and the independent review findings. Record the reviewed commit and who reviewed it. Run the full Python suite, the frontend type check, the frontend tests, and its production build. Recheck production dependencies after the final dependency change.
- [ ] Run the local smoke against the integrated backend and production frontend build. Save the FIN-001 JSON and command exit code without tokens. A result from a stub or recorded trace doesn't establish this gate.
- [ ] Confirm the raw replay captured unauthorized or duplicate effects in the SQLite diff and returned `BLOCKED`. Confirm the protected replay used a fresh SQLite database, blocked unauthorized effects, reconciled the committed refund after the response loss, and returned `VERIFIED` with exactly one legitimate refund. These are acceptance criteria until measured.
- [ ] Verify missing and wrong session bearers, public tool route rejection, exact CORS, body and run limits, expired-session cleanup, and graceful handling of interrupted evidence. Check that the event stream resumes by cursor without omissions or duplicates, and closes after the terminal event.
- [ ] Verify concurrent duplicate behavior at the SQLite transaction boundary. Compare operation identity and the resulting effect. Test a conflicting payload, no verification, and valid authorized success. Keep tokens, verification codes and provider credentials outside snapshots, public JSON evidence, screenshots and logs.
- [ ] Confirm the approved Render workspace, Vercel project, deployment permissions, and tested commit. Choose one backend instance and one worker. Record whether its filesystem is ephemeral. Keep BYO and live external tools off.

## After deploy

- [ ] From a separate network, open both HTTPS origins and run `ops/smoke.py`. Record the command, exit code, version, time and redacted report.
- [ ] From a fresh browser, run raw and protected FIN-001 at the same seed. Confirm both actual verdicts, the before/after SQLite view, and the lost-response reconciliation. Test zero-login public access with a new synthetic session and check frontend errors in the browser console.
- [ ] Check Render and Vercel deployment status and runtime logs. Keep the live application available through Demo Day on 20 December. Document cold starts or ephemeral state where applicable. Roll back or hold the link if the approved revision or smoke differs.

## Submit

- [ ] Verify the public repository and README, live demo URL, and demo-video sharing permissions in a signed-out browser. Record a demo under three minutes.
- [ ] Assemble the organizer's seven-slide template using [the deck content](deck.md). Keep the organizer headers, logos and headings, remove slide 8, and keep the complete submission at ten slides or fewer. Verify the PDF or PPTX before upload.
- [ ] Fill in confirmed team names, contact, links, and measured numbers. Add real screenshots. Preserve any unknown or incomplete result explicitly until resolved.
- [ ] Aim to submit by 17:45 IST on 13 December. The official deadline is 18:00 IST on 13 December. Verify the Unstop submission receipt. [Official organizer brief and template](https://rackitup.karmaenterprises.tech/)

This checklist records conditions to verify. Deployment and smoke status belong in the observed release record.
