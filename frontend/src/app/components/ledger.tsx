import { useState } from "react";
import type { Evidence, RowDiff } from "../../lib/contracts";
import { rupees } from "../../lib/story";

type Row = NonNullable<RowDiff["after"]>;
type View = "diff" | "before" | "after";
type Line = { pk: string; row: Row; change?: RowDiff["change"]; before?: Row | null; after?: Row | null };

const viewNames: Record<View, string> = { diff: "Changes", before: "Before", after: "After" };
const columnNames: Record<string, string> = {
  id: "Row ID", order_id: "Order", customer_id: "Customer", amount_paise: "Amount", paid_paise: "Paid",
  display_name: "Name", principal_id: "Verified for", action: "Action",
};
const columnOrder = ["id", "order_id", "customer_id", "display_name", "principal_id", "action", "amount_paise", "paid_paise"];

function cell(column: string, value: Row[string]) {
  if (value === null || value === undefined) return "—";
  if (column.endsWith("_paise") && typeof value === "number") return rupees(value);
  const content = String(value);
  return content.length > 14 ? <span title={content}>{content.slice(0, 8)}…</span> : content;
}

export function Ledger({ evidence, running }: { evidence?: Evidence; running: boolean }) {
  const [view, setView] = useState<View>("diff");
  const [table, setTable] = useState("refunds");

  if (!evidence) {
    return <p className="empty">{running ? "Waiting for recorded evidence." : "Run a replay to see the rows the database actually holds."}</p>;
  }

  const tables = [...new Set([
    ...Object.keys(evidence.before?.tables ?? {}),
    ...Object.keys(evidence.after?.tables ?? {}),
    ...evidence.diff.map((entry) => entry.table),
  ])];
  const active = tables.includes(table) ? table : tables[0] ?? "";
  const snapshot = view === "diff" ? null : evidence[view];
  const lines: Line[] = view === "diff"
    ? evidence.diff.filter((entry) => entry.table === active).map((entry) => ({
      pk: entry.pk, row: (entry.after ?? entry.before) as Row, change: entry.change,
      before: entry.before, after: entry.after,
    }))
    : (snapshot?.tables[active] ?? []).map((row, index) => ({ pk: String(row.id ?? index), row }));
  const columns = columnOrder.filter((column) => lines.some((line) => column in line.row));
  const flagged = new Set(evidence.violations.flatMap((finding) => finding.row_refs));

  return <div className="ledger">
    <div className="ledger-controls">
      <div className="segmented" role="group" aria-label="Database view">
        {(Object.keys(viewNames) as View[]).map((item) => <button key={item} type="button"
          data-testid={"ledger-" + item} aria-pressed={view === item} onClick={() => setView(item)}>
          {viewNames[item]}
        </button>)}
      </div>
      <label className="table-picker">Table
        <select value={active} onChange={(event) => setTable(event.target.value)}>
          {tables.map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
      </label>
    </div>

    {view !== "diff" && !snapshot && <p className="empty">This snapshot is unavailable.</p>}
    {(view === "diff" || snapshot) && !lines.length && <p className="empty">
      {view === "diff" ? "No rows changed in this table." : "This table had no rows."}
    </p>}
    {!!lines.length && <>
      <div className="table-scroll" tabIndex={0} role="region" aria-label={active + " rows"}>
        <table>
          <thead><tr>
            {view === "diff" && <th scope="col">Change</th>}
            {columns.map((column) => <th key={column} scope="col" data-numeric={column.endsWith("_paise") || undefined}>
              {columnNames[column]}
            </th>)}
            <th scope="col">Check</th>
          </tr></thead>
          <tbody>
            {lines.map((line) => {
              const bad = flagged.has(active + ":" + line.pk) && view !== "before";
              return <tr key={line.pk} data-change={line.change} data-flagged={bad || undefined}>
                {view === "diff" && <td><span className="chip" data-tone={bad ? "danger" : "neutral"}>{line.change}</span></td>}
                {columns.map((column) => <td key={column} data-numeric={column.endsWith("_paise") || undefined}>
                  {cell(column, line.row[column])}
                </td>)}
                <td>{bad ? <span className="flag">Violates a rule</span> : <span className="quiet">No violation</span>}</td>
              </tr>;
            })}
          </tbody>
        </table>
      </div>
      <details className="raw">
        <summary>Full rows as JSON</summary>
        <pre>{JSON.stringify(lines.map((line) => view === "diff"
          ? { id: line.pk, change: line.change, before: line.before, after: line.after } : line.row), null, 2)}</pre>
      </details>
    </>}
  </div>;
}

export function Findings({ evidence }: { evidence?: Evidence }) {
  if (!evidence) return null;
  return <div className="findings">
    <h3>Rule violations <span>{evidence.violations.length}</span></h3>
    {!evidence.violations.length && <p className="quiet">No violations were recorded for this run.</p>}
    <ul>
      {evidence.violations.map((finding, index) => <li key={index} data-severity={finding.severity}>
        <p>{finding.message}</p>
        <small>
          <code>{finding.rule_id}</code> · {finding.severity}
          {!!finding.event_seqs.length && " · events " + finding.event_seqs.join(", ")}
        </small>
      </li>)}
    </ul>
  </div>;
}
