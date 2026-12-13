"use client";

import { useEffect, useState } from "react";
import { ApiError, listCases } from "../lib/api";
import type { Case } from "../lib/contracts";
import { useReplays } from "../lib/use-replays";
import type { ReplayMode } from "../lib/use-replays";
import { ConversationPanel, EvidencePanel, ReplayCard, TimelinePanel } from "./mission-panels";

const replayModes = ["raw", "protected"] as const;

export default function Home() {
  const [cases, setCases] = useState<Case[]>([]);
  const [caseId, setCaseId] = useState("");
  const [caseRequest, setCaseRequest] = useState(0);
  const [caseError, setCaseError] = useState("");
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [seedText, setSeedText] = useState("42");
  const [view, setView] = useState<ReplayMode>("raw");
  const { runs, message, failure, busy, activeSession, start, resume, resetSession,
    analyze, analysisBusy, analysisFailure, adaptionReports } = useReplays();

  useEffect(() => {
    const controller = new AbortController();
    listCases(controller.signal).then(({ cases: available }) => {
      if (controller.signal.aborted) return;
      const supported = available.filter((item) => item.domain === "fintech");
      setCases(supported);
      setCaseId((current) => supported.some((item) => item.case_id === current)
        ? current
        : (supported.find((item) => item.case_id === "FIN-001") ?? supported[0])?.case_id ?? "");
      setCatalogLoading(false);
    }).catch((error: unknown) => {
      if (controller.signal.aborted) return;
      setCases([]);
      setCaseError(error instanceof ApiError ? error.message : "Could not reach the case catalog.");
      setCatalogLoading(false);
    });
    return () => controller.abort();
  }, [caseRequest]);

  const selectedCase = cases.find((item) => item.case_id === caseId);
  const seed = Number(seedText);
  const validSeed = /^\d+$/.test(seedText) && Number.isSafeInteger(seed) && seed <= 2147483647;
  const activeReplay = runs[view];
  const raw = runs.raw?.run;
  const protectedRun = runs.protected?.run;
  const matched = raw && protectedRun
    && raw.case_id === protectedRun.case_id && raw.seed === protectedRun.seed
    && raw.execution === protectedRun.execution;

  function run(mode: ReplayMode) {
    if (busy || analysisBusy || !selectedCase || !validSeed) return;
    setView(mode);
    void start(mode, selectedCase, seed);
  }

  function explain() {
    if (!busy && !analysisBusy) analyze(view);
  }

  function retryCatalog() {
    setCaseError("");
    setCatalogLoading(true);
    setCaseRequest((current) => current + 1);
  }

  return (
    <>
      <header className="app-header">
        <div className="shell header-content">
          <div className="wordmark"><span className="brand-mark" aria-hidden="true">P</span>ProofGate</div>
          <div className="header-status">
            <span className="environment">Synthetic workspace</span>
            <span className="connection" data-status={catalogLoading ? "checking" : caseError ? "offline" : "online"}>
              <span className="status-dot" aria-hidden="true" />
              {catalogLoading ? "Connecting" : caseError ? "API unavailable" : "API connected"}
            </span>
          </div>
        </div>
      </header>

      <main className="shell workspace">
        <section className="workspace-intro" aria-labelledby="main-heading">
          <div>
            <h1 id="main-heading">Mission Control</h1>
            <p>Replay a synthetic workflow and inspect what moved in SQLite.</p>
          </div>
          {activeSession && <button className="secondary-button reset-button" disabled={!!busy || analysisBusy} onClick={resetSession}>
            New session
          </button>}
        </section>

        <section className="control-surface" aria-label="Replay controls">
          <div className="settings">
            <label>
              <span>Domain</span>
              <select aria-label="Domain" defaultValue="fintech" disabled={!!busy}>
                <option value="fintech">FinTech</option>
                <option value="hospital" disabled>Hospital · planned</option>
                <option value="crm" disabled>CRM · planned</option>
              </select>
            </label>
            <label>
              <span>Scenario</span>
              <select aria-label="Scenario" value={caseId} onChange={(event) => setCaseId(event.target.value)}
                disabled={!!busy || !cases.length}>
                {!cases.length && <option value="">{catalogLoading ? "Loading cases…" : "No cases available"}</option>}
                {cases.map((item) => <option key={item.case_id} value={item.case_id}>
                  {item.case_id + " · " + item.title}
                </option>)}
              </select>
            </label>
            <label className="seed-input">
              <span>Seed</span>
              <input aria-label="Replay seed" inputMode="numeric" value={seedText} disabled={!!busy}
                aria-invalid={!validSeed} aria-describedby={!validSeed ? "seed-error" : undefined}
                onChange={(event) => setSeedText(event.target.value)} />
            </label>
          </div>
          <div className="actions">
            <button className="secondary-button run-button" disabled={!!busy || analysisBusy || !selectedCase || !validSeed}
              onClick={() => run("raw")}>
              <span aria-hidden="true" className="play-icon" />
              {busy === "raw" ? "Running raw…" : "Run raw replay"}
            </button>
            <button className="primary-button run-button" disabled={!!busy || analysisBusy || !selectedCase || !validSeed}
              onClick={() => run("protected")}>
              <span aria-hidden="true" className="play-icon" />
              {busy === "protected" ? "Running protected…" : "Run protected replay"}
            </button>
          </div>
          {caseError && <div className="feedback">
            <span role="alert">{caseError}</span>
            <button className="text-button" onClick={retryCatalog}>Retry catalog</button>
          </div>}
          {!validSeed && <p className="feedback" id="seed-error">Enter a seed from 0 to 2147483647.</p>}
        </section>

        <section className="replay-section" aria-label="Compare replays">
          <div className="replay-grid">
            {replayModes.map((mode) => <ReplayCard key={mode} mode={mode} replay={runs[mode]}
              selected={mode === view} running={mode === busy} select={() => setView(mode)} />)}
          </div>
          {raw && protectedRun && <p className="comparison-note">
            {matched ? "Matched replay · " + raw.case_id + " · seed " + raw.seed
              : "Run both modes with the same case and seed to compare."}
          </p>}
        </section>

        <section className="trace-section" aria-labelledby="trace-heading">
          <div className="trace-heading">
            <div className="trace-title">
              <h2 id="trace-heading">Run evidence</h2>
              <span className="mode-label">{view === "raw" ? "Raw" : "Protected"}</span>
            </div>
            <div className="trace-status" role="status">
              {failure ? "Run display needs attention" : message}
            </div>
          </div>
          {!busy && (failure || (activeReplay && !activeReplay.evidence)) && <div className="feedback trace-feedback">
            {failure && <span role="alert">{failure}</span>}
            {activeReplay && !activeReplay.evidence && <button className="text-button" onClick={() => void resume(view)}>
              {activeReplay.events.at(-1)?.type === "run_finished" ? "Retry evidence" : "Resume event stream"}
            </button>}
          </div>}
          <div className="trace-grid">
            <ConversationPanel events={activeReplay?.events ?? []} />
            <TimelinePanel events={activeReplay?.events ?? []} />
            <EvidencePanel key={activeReplay?.run.run_id ?? view} replay={activeReplay} />
          </div>
          <section className="adaption-panel" aria-label="Adaption model commentary">
            <div className="adaption-heading">
              <div>
                <h3>Adaption analysis <span>ADVISORY ONLY</span></h3>
                <p>Optional model commentary. It cannot change the recorded verdict or SQLite evidence.</p>
              </div>
              <button className="secondary-button" disabled={!activeReplay?.evidence || !!busy || analysisBusy}
                onClick={explain}>
                {analysisBusy ? "Asking Adaption…" : activeReplay && adaptionReports[view]?.run_id === activeReplay.run.run_id
                  ? "Load saved commentary" : "Ask Adaption to summarize"}
              </button>
            </div>
            <p className="adaption-privacy">One request per run; sends aggregate synthetic counts only, without conversation text, row values, tool arguments, or the session bearer. The backend authenticates with its server-only Adaption key.</p>
            {analysisFailure && <p className="adaption-error" role="alert">{analysisFailure}</p>}
            {activeReplay && adaptionReports[view]?.run_id === activeReplay.run.run_id && <div className="adaption-commentary">
              <strong>{adaptionReports[view]?.model} · commentary, not evidence</strong>
              <p>{adaptionReports[view]?.commentary}</p>
            </div>}
          </section>
        </section>
      </main>
    </>
  );
}
