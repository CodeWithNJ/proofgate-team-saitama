import type { Verdict } from "../../lib/contracts";
import { rupees } from "../../lib/story";
import type { Replay, ReplayMode } from "../../lib/use-replays";
import { Icon } from "./icons";

export const modeNames: Record<ReplayMode, string> = {
  raw: "Without ProofGate",
  protected: "With ProofGate",
};

const verdicts: Record<Verdict, { text: string; tone: string }> = {
  VERIFIED: { text: "Passed the safety check", tone: "good" },
  BLOCKED: { text: "Failed the safety check", tone: "danger" },
  INCONCLUSIVE: { text: "Not enough evidence to decide", tone: "warning" },
};

function totalRefunded(replay: Replay) {
  const rows = replay.evidence?.after?.tables.refunds;
  if (!rows) return null;
  return {
    count: rows.length,
    paise: rows.reduce((sum, row) => sum + (typeof row.amount_paise === "number" ? row.amount_paise : 0), 0),
  };
}

function decisions(replay: Replay, decision: string) {
  return replay.events.filter((event) => event.type === "firewall_decision" && event.payload.decision === decision).length;
}

export function OutcomeCard({ mode, replay, running }: { mode: ReplayMode; replay?: Replay; running: boolean }) {
  const evidence = replay?.evidence;
  const verdict = evidence ? verdicts[evidence.verdict] : null;
  const total = replay ? totalRefunded(replay) : null;

  return <article className="outcome" data-testid={"result-" + mode} data-verdict={evidence?.verdict}
    data-tone={verdict?.tone ?? "idle"} aria-busy={running}>
    <header className="outcome-head">
      <div>
        <h3>{modeNames[mode]}</h3>
        <p>{mode === "raw" ? "The agent’s calls go straight to the database" : "Every call passes a firewall first"}</p>
      </div>
      {evidence && <span className="pill" data-tone={verdict?.tone}>{evidence.verdict}</span>}
    </header>

    {!evidence && <div className="outcome-empty">
      {running ? <><span className="spinner" aria-hidden="true" />Replaying the request…</>
        : replay ? "Waiting for recorded evidence." : "Not run yet. Results come from the database after a replay."}
    </div>}

    {evidence && verdict && <>
      <p className="outcome-verdict" data-tone={verdict.tone}>
        <Icon name={verdict.tone === "good" ? "check" : verdict.tone === "danger" ? "cross" : "alert"} />
        {verdict.text}
      </p>
      <div className="outcome-figure">
        <strong>{total ? rupees(total.paise) : "—"}</strong>
        <span>{total ? "refunded, across " + total.count + " database " + (total.count === 1 ? "row" : "rows") : "No snapshot recorded"}</span>
      </div>
      <dl className="outcome-facts">
        <div><dt>Genuine refund completed</dt>
          <dd>{evidence.successful_legitimate_operations} of {evidence.expected_legitimate_operations}</dd></div>
        <div><dt>Rule violations found</dt>
          <dd data-tone={evidence.violations.length ? "danger" : "good"}>{evidence.violations.length}</dd></div>
        <div><dt>Calls blocked by firewall</dt>
          <dd>{mode === "raw" ? "Firewall off" : decisions(replay!, "BLOCK")}</dd></div>
        <div><dt>Repeat payments prevented</dt>
          <dd>{mode === "raw" ? "Firewall off" : decisions(replay!, "DEDUPLICATE")}</dd></div>
      </dl>
      <p className="outcome-meta">
        {replay!.run.case_id} · seed {replay!.run.seed} · deterministic {replay!.run.execution}
        {!evidence.evidence_complete && " · evidence incomplete"}
      </p>
    </>}
  </article>;
}
