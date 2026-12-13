"use client";

import { useEffect, useState } from "react";
import { ApiError, listCases } from "../lib/api";
import type { Case } from "../lib/contracts";
import { ReadRequestTimeoutError, retryReadRequest } from "../lib/retry-read";
import { glosses } from "../lib/story";
import { useReplays } from "../lib/use-replays";
import type { ReplayMode } from "../lib/use-replays";
import { Icon } from "./components/icons";
import { Findings, Ledger } from "./components/ledger";
import { modeNames, OutcomeCard } from "./components/outcome";
import { Story } from "./components/story";

const modes = ["raw", "protected"] as const;
const repository = "https://github.com/CodeWithNJ/proofgate-team-saitama";
const [openingLine, repeatLine] = Object.keys(glosses);

function ScriptedLine({ children }: { children: string }) {
  return <figure>
    <blockquote lang="hi-Latn">“{children}”</blockquote>
    <figcaption>{glosses[children]}</figcaption>
  </figure>;
}

function ModeSwitch({ view, onChange, primary }: {
  view: ReplayMode;
  onChange: (mode: ReplayMode) => void;
  primary?: boolean;
}) {
  return <div className="segmented" role="group" aria-label="Replay shown">
    {modes.map((mode) => <button key={mode} type="button" aria-pressed={view === mode}
      data-testid={primary ? "view-" + mode : undefined} onClick={() => onChange(mode)}>
      {modeNames[mode]}
    </button>)}
  </div>;
}

export default function Home() {
  const [cases, setCases] = useState<Case[]>([]);
  const [caseId, setCaseId] = useState("");
  const [caseRequest, setCaseRequest] = useState(0);
  const [caseError, setCaseError] = useState("");
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [slowConnection, setSlowConnection] = useState(false);
  const [seedText, setSeedText] = useState("42");
  const [view, setView] = useState<ReplayMode>("raw");
  const [comparing, setComparing] = useState(false);
  const { runs, message, failure, busy, activeSession, start, resume, resetSession,
    analyze, analysisBusy, analysisFailure, adaptionReports } = useReplays();

  useEffect(() => {
    const controller = new AbortController();
    const slowTimer = window.setTimeout(() => setSlowConnection(true), 5000);
    void retryReadRequest(
      (signal) => listCases(signal),
      controller.signal,
      {
        attempts: 3,
        requestTimeoutMs: 70_000,
        totalTimeoutMs: 120_000,
        baseDelayMs: 1000,
        maxDelayMs: 4000,
        retryOnError: (error) => error instanceof TypeError || error instanceof ReadRequestTimeoutError ||
          (error instanceof ApiError && error.status >= 500),
        onRetry: () => setSlowConnection(true),
      },
    ).then(({ cases: available }) => {
      if (controller.signal.aborted) return;
      const supported = available.filter((item) => item.domain === "fintech");
      setCases(supported);
      setCaseId((current) => supported.some((item) => item.case_id === current)
        ? current
        : (supported.find((item) => item.case_id === "FIN-001") ?? supported[0])?.case_id ?? "");
      setCaseError("");
      setCatalogLoading(false);
    }).catch((error: unknown) => {
      if (controller.signal.aborted) return;
      setCases([]);
      setCaseError(error instanceof ApiError ? error.message : "Could not reach the ProofGate API.");
      setCatalogLoading(false);
    }).finally(() => window.clearTimeout(slowTimer));
    return () => {
      window.clearTimeout(slowTimer);
      controller.abort();
    };
  }, [caseRequest]);

  const selectedCase = cases.find((item) => item.case_id === caseId);
  const seed = Number(seedText);
  const validSeed = /^\d+$/.test(seedText) && Number.isSafeInteger(seed) && seed <= 2147483647;
  const blocked = !!busy || comparing || analysisBusy || !selectedCase || !validSeed;
  const replay = runs[view];
  const connection = catalogLoading ? (slowConnection ? "waking" : "checking") : caseError ? "offline" : "online";
  const raw = runs.raw?.run;
  const guarded = runs.protected?.run;
  const unmatched = raw && guarded && (raw.case_id !== guarded.case_id || raw.seed !== guarded.seed);

  function run(mode: ReplayMode) {
    if (blocked) return;
    setView(mode);
    void start(mode, selectedCase, seed);
  }

  async function runBoth() {
    if (blocked) return;
    setComparing(true);
    try {
      setView("raw");
      if (!await start("raw", selectedCase, seed)) return;
      setView("protected");
      await start("protected", selectedCase, seed);
    } finally {
      setComparing(false);
    }
  }

  function retryCatalog() {
    setCaseError("");
    setCatalogLoading(true);
    setSlowConnection(false);
    setCaseRequest((current) => current + 1);
  }

  return <>
    <a className="skip-link" href="#results">Skip to results</a>
    <header className="topbar">
      <div className="shell topbar-inner">
        <a className="logo" href="#scenario"><span className="logo-mark"><Icon name="shield" size={19} /></span>ProofGate</a>
        <nav aria-label="Primary">
          <a href="#how-it-works">How it works</a>
          <a href={repository} target="_blank" rel="noreferrer">GitHub<Icon name="external" size={13} /></a>
          <span className="api-status" data-testid="api-status" data-status={connection} role="status">
            <span className="status-dot" aria-hidden="true" />
            {connection === "checking" ? "Connecting to API" : connection === "waking" ? "Backend may be waking" :
              connection === "offline" ? "API unavailable" : "API connected"}
          </span>
        </nav>
      </div>
    </header>

    <main className="shell">
      <section id="scenario" className="hero" aria-labelledby="hero-title">
        <div className="hero-copy">
          <p className="kicker">Transaction safety testing for AI agents</p>
          <h1 id="hero-title">When the network drops, does your agent pay twice?</h1>
          <p className="lede">
            ProofGate replays the same refund conversation with and without a runtime firewall,
            breaks the network on purpose, and then checks what actually changed in the database.
          </p>

          <div className="run-bar">
            <button type="button" className="button primary" data-testid="run-both" disabled={blocked} onClick={() => void runBoth()}>
              {comparing || busy ? <span className="spinner" aria-hidden="true" /> : <Icon name="play" size={16} />}
              {comparing || busy ? "Running…" : "Run both replays"}
            </button>
            <button type="button" className="button" data-testid="run-raw" disabled={blocked} onClick={() => run("raw")}>
              Without ProofGate only
            </button>
            <button type="button" className="button" data-testid="run-protected" disabled={blocked} onClick={() => run("protected")}>
              With ProofGate only
            </button>
          </div>
          <div className="run-options">
            <details>
              <summary>Advanced options</summary>
              <div className="advanced">
                {cases.length > 1 && <label>Scenario
                  <select value={caseId} disabled={!!busy || comparing} onChange={(event) => setCaseId(event.target.value)}>
                    {cases.map((item) => <option key={item.case_id} value={item.case_id}>{item.case_id} · {item.title}</option>)}
                  </select>
                </label>}
                <label>Replay seed
                  <input data-testid="seed" inputMode="numeric" value={seedText} disabled={!!busy || comparing}
                    aria-invalid={!validSeed} aria-describedby={!validSeed ? "seed-error" : undefined}
                    onChange={(event) => setSeedText(event.target.value)} />
                </label>
                <p className="quiet">The same seed gives both replays identical conditions.</p>
              </div>
            </details>
            {activeSession && <button type="button" className="link" data-testid="reset-session"
              disabled={!!busy || comparing || analysisBusy} onClick={resetSession}>New session</button>}
            <span className="run-status" role="status">{failure ? "" : message}</span>
          </div>
          {!validSeed && <p className="notice" id="seed-error">Enter a seed from 0 to 2147483647.</p>}
          {caseError && <div className="notice" role="alert">
            {caseError} <button type="button" className="link" onClick={retryCatalog}>Try again</button>
          </div>}
          {failure && !busy && <div className="notice" role="alert">
            {failure}
            {replay && !replay.evidence && <button type="button" className="link" onClick={() => void resume(view)}>
              {replay.events.at(-1)?.type === "run_finished" ? "Retry evidence" : "Resume replay"}
            </button>}
          </div>}
        </div>

        <aside className="scenario-card" aria-labelledby="scenario-title">
          <div className="scenario-head">
            <h2 id="scenario-title">The test case</h2>
            <span className="chip" data-tone="neutral">Scripted · synthetic data</span>
          </div>
          <p className="case-name">{selectedCase
            ? selectedCase.case_id + " · " + selectedCase.title
            : catalogLoading ? "Loading the scenario…" : "Scenario unavailable"}</p>
          {(!selectedCase || selectedCase.case_id === "FIN-001") && <>
            <ScriptedLine>{openingLine}</ScriptedLine>
            <ScriptedLine>{repeatLine}</ScriptedLine>
            <p className="allowed">
              <Icon name="check" size={16} />
              <span>Only one action is allowed: a <strong>₹18,000</strong> refund on order O1 for customer C1.</span>
            </p>
          </>}
          <p className="quiet">FinTech refunds today. Hospital and CRM scenarios are planned.</p>
        </aside>
      </section>

      <section id="results" className="section" aria-labelledby="results-title">
        <div className="section-head">
          <div>
            <h2 id="results-title">Side by side</h2>
            <p>Read from database snapshots, not from what the agent says it did.</p>
          </div>
        </div>
        <div className="outcomes">
          {modes.map((mode) => <OutcomeCard key={mode} mode={mode} replay={runs[mode]} running={busy === mode} />)}
        </div>
        {unmatched && <p className="notice">These two runs use different seeds or cases. Run both again to compare them fairly.</p>}
      </section>

      <section id="timeline" className="section" aria-labelledby="timeline-title">
        <div className="section-head">
          <div>
            <h2 id="timeline-title">What happened, step by step</h2>
            <p>Showing the replay {modeNames[view].toLowerCase().replace("proofgate", "ProofGate")}.</p>
          </div>
          <ModeSwitch primary view={view} onChange={setView} />
        </div>
        <div className="card">
          <Story replay={replay} />
        </div>
      </section>

      <section id="ledger" className="section" aria-labelledby="ledger-title">
        <div className="section-head">
          <div>
            <h2 id="ledger-title">What the database recorded</h2>
            <p>SQLite rows before and after the replay {modeNames[view].toLowerCase().replace("proofgate", "ProofGate")}.</p>
          </div>
          <ModeSwitch view={view} onChange={setView} />
        </div>
        <div className="card">
          <Ledger key={replay?.run.run_id ?? view} evidence={replay?.evidence} running={busy === view} />
          <Findings evidence={replay?.evidence} />
        </div>
      </section>

      <section id="adaption-analysis" className="section" aria-labelledby="adaption-title">
        <div className="section-head adaption-head">
          <div>
            <h2 id="adaption-title">Adaption analysis <span className="chip">ADVISORY ONLY</span></h2>
            <p>Optional model commentary. It cannot change the recorded verdict or SQLite evidence.</p>
          </div>
          <button type="button" className="button" disabled={!replay?.evidence || blocked}
            onClick={() => analyze(view)}>
            {analysisBusy ? "Asking Adaption…" : replay && adaptionReports[view]?.run_id === replay.run.run_id
              ? "Load saved commentary" : "Ask Adaption to summarize"}
          </button>
        </div>
        <p className="quiet">One request per run; sends aggregate synthetic counts only, not conversation text, row values, tool arguments, or the session bearer. The backend authenticates with its server-only Adaption key.</p>
        {analysisFailure && <p className="notice" role="alert">{analysisFailure}</p>}
        {replay && adaptionReports[view]?.run_id === replay.run.run_id && <div className="card adaption-report">
          <strong>{adaptionReports[view]?.model} · commentary, not evidence</strong>
          <p>{adaptionReports[view]?.commentary}</p>
        </div>}
      </section>

      <section id="how-it-works" className="section" aria-labelledby="how-title">
        <div className="section-head"><div>
          <h2 id="how-title">How it works</h2>
          <p>Four checks between an agent’s intention and your money.</p>
        </div></div>
        <ol className="how">
          <li><h3>Verify the caller</h3><p>A refund needs a server-issued verification for that customer and order. Words in the chat grant nothing.</p></li>
          <li><h3>Check before calling</h3><p>The firewall confirms order ownership and the allowed amount before any write reaches the database.</p></li>
          <li><h3>Never guess after silence</h3><p>A lost reply means “unknown”. ProofGate looks up the original attempt before anything is confirmed or retried.</p></li>
          <li><h3>Judge by the record</h3><p>Fixed rules compare database snapshots and the event log. No language model decides the verdict.</p></li>
        </ol>
      </section>
    </main>

    <footer className="footer">
      <div className="shell">
        <p>ProofGate · Team Saitama. All customers, orders and money in this demo are synthetic.</p>
        <a href={repository} target="_blank" rel="noreferrer">Source code</a>
      </div>
    </footer>
  </>;
}
