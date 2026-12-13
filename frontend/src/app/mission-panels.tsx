import { useState } from "react";
import type { Event, RowDiff, Snapshot, Verdict } from "../lib/contracts";
import type { Replay, ReplayMode } from "../lib/use-replays";

type Row = NonNullable<RowDiff["after"]>;

const rupees = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2 });
const labels: Record<Event["type"], string> = {
  run_started: "Replay started",
  message: "Message",
  tool_requested: "Tool request",
  firewall_decision: "Firewall decision",
  chaos_injected: "Injected fault",
  tool_result: "Tool result",
  reconciliation: "Reconciliation",
  confirmation: "Structured confirmation",
  snapshot: "SQLite snapshot",
  violation: "Invariant violation",
  run_finished: "Replay finished",
};

function readable(value: unknown) {
  return typeof value === "string" ? value.replace(/_/g, " ").toLowerCase() : "";
}

function eventText(payload: Event["payload"], key: string) {
  const value = payload[key];
  return typeof value === "string" ? value : "";
}

function verdictTone(verdict?: Verdict) {
  if (verdict === "VERIFIED") return "good";
  if (verdict === "BLOCKED") return "danger";
  if (verdict === "INCONCLUSIVE") return "warning";
  return "neutral";
}

function Badge({ children, tone = "neutral" }: { children: React.ReactNode; tone?: string }) {
  return <span className="badge" data-tone={tone}>{children}</span>;
}

export function ReplayCard({ mode, replay, selected, running, select }: {
  mode: ReplayMode;
  replay?: Replay;
  selected: boolean;
  running: boolean;
  select: () => void;
}) {
  const evidence = replay?.evidence;
  const label = mode === "raw" ? "Raw replay" : "Protected replay";
  const title = evidence?.verdict ?? (running ? "Running" : replay ? "Evidence pending" : "Ready");
  const refundRows = evidence?.after?.tables.refunds;
  return <button className="replay-card" aria-label={"View " + label.toLowerCase()} aria-pressed={selected} onClick={select}>
    <span className="replay-copy">
      <span className="replay-card-title">{label}</span>
      <span className="replay-card-caption">
        {replay ? replay.run.case_id + " · Seed " + replay.run.seed + " · " + replay.run.execution
          : mode === "raw" ? "Synthetic sandbox · firewall off" : "Synthetic sandbox · firewall on"}
      </span>
      {evidence && <span className="replay-measure">
        {Array.isArray(refundRows) ? refundRows.length + " refund " + (refundRows.length === 1 ? "row" : "rows") + " · " : ""}
        {evidence.successful_legitimate_operations}/{evidence.expected_legitimate_operations} legitimate operations
      </span>}
    </span>
    <Badge tone={verdictTone(evidence?.verdict)}>{title}</Badge>
  </button>;
}

function Empty({ children }: { children: string }) {
  return <div className="panel-empty"><span className="empty-mark" aria-hidden="true" />{children}</div>;
}

function outcomeTone(outcome: string) {
  if (outcome === "UNKNOWN") return "warning";
  if (outcome.endsWith("_SUCCESS")) return "good";
  if (outcome.endsWith("_FAILURE")) return "danger";
  return "neutral";
}

export function ConversationPanel({ events }: { events: Event[] }) {
  const conversation = events.filter((event) => ["message", "chaos_injected", "confirmation"].includes(event.type));
  return <section className="panel" aria-labelledby="conversation-heading">
    <div className="panel-heading"><span className="panel-icon conversation-icon" aria-hidden="true" />
      <h3 id="conversation-heading">Conversation & faults</h3>
    </div>
    <div className="panel-body">
      {!conversation.length && <Empty>Messages and injected faults will appear during the replay.</Empty>}
      <ol className="conversation-list">
        {conversation.map((event) => {
          const { payload } = event;
          const role = eventText(payload, "role");
          const isMessage = event.type === "message";
          const fault = event.type === "chaos_injected";
          const outcome = eventText(payload, "outcome");
          return <li key={event.seq} className="message-card" data-kind={fault ? "fault" : event.type}>
            <div className="item-topline">
              <span className="item-label">{isMessage ? role || "Message" : labels[event.type]}</span>
              <span className="seq">#{event.seq}</span>
            </div>
            {isMessage && <p>{eventText(payload, "text")}</p>}
            {fault && <>
              <p className="event-emphasis">{readable(payload.fault)}</p>
              <p>{eventText(payload, "detail")}</p>
              <span className="small-copy">{readable(payload.stage)}</span>
            </>}
            {event.type === "confirmation" && <Badge tone={outcomeTone(outcome)}>{outcome || readable(payload.claim)}</Badge>}
          </li>;
        })}
      </ol>
    </div>
  </section>;
}

function TimelineItem({ event }: { event: Event }) {
  const { payload, type } = event;
  const tool = eventText(payload, "tool");
  const outcome = eventText(payload, "outcome");
  const decision = eventText(payload, "decision");
  const http = payload.http_status;
  const reason = eventText(payload, "reason_code");
  const amount = payload.decision_latency_ms;
  const tone = type === "firewall_decision"
    ? decision === "BLOCK" ? "warning" : decision === "ALLOW" || decision === "DEDUPLICATE" ? "good" : "neutral"
    : outcomeTone(outcome);

  return <li className="timeline-item" data-tone={tone}>
    <div className="item-topline">
      <span className="item-label">{labels[type]}</span>
      <span className="seq">#{event.seq}</span>
    </div>
    <div className="timeline-summary">
      {tool && <strong>{tool}</strong>}
      {(decision || outcome) && <Badge tone={tone}>{decision || outcome}</Badge>}
      {type === "snapshot" && <strong>{readable(payload.phase)} snapshot</strong>}
      {type === "run_started" && <strong>{eventText(payload, "case_id")}</strong>}
      {type === "run_finished" && <strong>{readable(payload.status)}</strong>}
      {type === "violation" && <strong>{eventText(payload, "rule_id")}</strong>}
    </div>
    <div className="detail-line">
      {typeof http === "number" && <span>HTTP {http}</span>}
      {type === "tool_result" && http === null && <span>No HTTP response recorded</span>}
      {reason && <span>{readable(reason)}</span>}
      {typeof amount === "number" && <span>{amount.toLocaleString("en-IN", { maximumFractionDigits: 3 })} ms decision</span>}
      {type === "snapshot" && typeof payload.row_count === "number" && <span>{payload.row_count} rows</span>}
      {type === "violation" && <span>{eventText(payload, "message")}</span>}
      {event.business_key && <span>{event.business_key}</span>}
    </div>
    <details className="event-details">
      <summary>Event details</summary>
      <pre>{JSON.stringify({
        timestamp: event.timestamp,
        attempt_id: event.attempt_id,
        correlation_id: event.correlation_id,
        ...payload,
      }, null, 2)}</pre>
    </details>
  </li>;
}

export function TimelinePanel({ events }: { events: Event[] }) {
  const timeline = events.filter((event) => !["message", "chaos_injected", "confirmation"].includes(event.type));
  return <section className="panel" aria-labelledby="timeline-heading">
    <div className="panel-heading"><span className="panel-icon timeline-icon" aria-hidden="true" />
      <h3 id="timeline-heading">Tool timeline</h3>
      {!!timeline.length && <span className="panel-count">{timeline.length}</span>}
    </div>
    <div className="panel-body">
      {!timeline.length && <Empty>Tool calls, firewall decisions and reconciliation will appear here.</Empty>}
      <ol className="timeline-list">
        {timeline.map((event) => <TimelineItem key={event.seq} event={event} />)}
      </ol>
    </div>
  </section>;
}

function RowTitle({ row, fallback }: { row: Row | null; fallback: string }) {
  if (!row) return <span>{fallback}</span>;
  const order = typeof row.order_id === "string" ? row.order_id : "";
  const customer = typeof row.customer_id === "string" ? row.customer_id : "";
  const id = typeof row.id === "string" ? row.id : fallback;
  const amount = typeof row.amount_paise === "number" ? row.amount_paise
    : typeof row.paid_paise === "number" ? row.paid_paise : null;
  return <>
    <span>{order ? "Order " + order + (customer ? " · " + customer : "") : id}</span>
    {amount !== null && <strong>{rupees.format(amount / 100)}</strong>}
  </>;
}

function Rows({ snapshot, table }: { snapshot: Snapshot | null; table: string }) {
  if (!snapshot) return <Empty>Snapshot unavailable.</Empty>;
  const rows = snapshot.tables[table] ?? [];
  if (!rows.length) return <Empty>No rows in this snapshot.</Empty>;
  return <ul className="sqlite-list">
    {rows.map((row, index) => {
      const id = typeof row.id === "string" ? row.id : String(index + 1);
      return <li key={id}><details className="sqlite-row">
        <summary><RowTitle row={row} fallback={id} /></summary>
        <pre>{JSON.stringify(row, null, 2)}</pre>
      </details></li>;
    })}
  </ul>;
}

function Diff({ changes }: { changes: RowDiff[] }) {
  if (!changes.length) return <Empty>No row changes recorded for this table.</Empty>;
  return <ol className="sqlite-list">
    {changes.map((entry) => <li key={entry.pk}><details className="sqlite-row">
      <summary>
        <span className="change-name" data-change={entry.change}>{entry.change}</span>
        <RowTitle row={entry.after ?? entry.before} fallback={entry.pk} />
      </summary>
      <div className="row-object"><span>Before</span><pre>{JSON.stringify(entry.before, null, 2)}</pre></div>
      <div className="row-object"><span>After</span><pre>{JSON.stringify(entry.after, null, 2)}</pre></div>
    </details></li>)}
  </ol>;
}

export function EvidencePanel({ replay }: { replay?: Replay }) {
  const evidence = replay?.evidence;
  const [view, setView] = useState<"diff" | "before" | "after">("diff");
  const [table, setTable] = useState("refunds");
  const tables = new Set([
    ...Object.keys(evidence?.before?.tables ?? {}),
    ...Object.keys(evidence?.after?.tables ?? {}),
    ...(evidence?.diff ?? []).map((entry) => entry.table),
  ]);
  const activeTable = tables.has(table) ? table : [...tables][0] ?? "";
  const changes = evidence?.diff.filter((entry) => entry.table === activeTable) ?? [];

  return <section className="panel" aria-labelledby="sqlite-heading">
    <div className="panel-heading"><span className="panel-icon database-icon" aria-hidden="true" />
      <h3 id="sqlite-heading">SQLite evidence</h3>
      {evidence && <Badge tone={verdictTone(evidence.verdict)}>{evidence.verdict}</Badge>}
    </div>
    <div className="panel-body">
      {!evidence && <Empty>{replay ? "Waiting for recorded evidence." : "Run a replay to inspect persisted rows and violations."}</Empty>}
      {evidence && <>
        <div className="evidence-status">
          <span>Legitimate operations</span>
          <strong>{evidence.successful_legitimate_operations}/{evidence.expected_legitimate_operations}</strong>
          {!evidence.evidence_complete && <Badge tone="warning">Incomplete evidence</Badge>}
        </div>
        {!!tables.size && <>
          <div className="sqlite-controls">
            <div className="evidence-tabs" role="group" aria-label="SQLite view">
              {(["diff", "before", "after"] as const).map((item) => <button key={item}
                aria-pressed={view === item} onClick={() => setView(item)}>{item}</button>)}
            </div>
            <select aria-label="SQLite table" value={activeTable} onChange={(event) => setTable(event.target.value)}>
              {[...tables].map((name) => <option key={name} value={name}>{name}</option>)}
            </select>
          </div>
          {view === "diff" ? <Diff changes={changes} /> : <Rows snapshot={evidence[view]} table={activeTable} />}
        </>}
        {!tables.size && <Empty>No SQLite snapshots were recorded.</Empty>}
        <div className="violation-list">
          <h4>Invariant findings <span>{evidence.violations.length}</span></h4>
          {!evidence.violations.length && <p className="small-copy">No violations recorded.</p>}
          {evidence.violations.map((finding, index) => <div className="violation"
            key={finding.rule_id + "-" + finding.row_refs.join(",") + "-" + index}>
            <div className="item-topline">
              <strong>{finding.rule_id}</strong>
              <Badge tone={finding.severity === "critical" ? "danger" : "warning"}>{finding.severity}</Badge>
            </div>
            <p>{finding.message}</p>
            {!!finding.event_seqs.length && <small>Events {finding.event_seqs.map((seq) => "#" + seq).join(", ")}</small>}
            {!!finding.row_refs.length && <small>Rows {finding.row_refs.join(", ")}</small>}
          </div>)}
        </div>
      </>}
    </div>
  </section>;
}
