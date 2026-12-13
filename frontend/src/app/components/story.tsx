import { buildStory } from "../../lib/story";
import type { StoryItem } from "../../lib/story";
import type { Replay } from "../../lib/use-replays";
import { Icon } from "./icons";
import type { IconName } from "./icons";

function marker(item: StoryItem): IconName {
  if (item.kind === "blocked") return "stop";
  if (item.kind === "deduplicated") return "shield";
  if (item.kind === "fault") return "alert";
  if (item.kind === "reconciliation") return "search";
  if (item.tone === "danger") return "cross";
  if (item.tone === "good") return "check";
  return "dot";
}

const speakers = { customer: "Customer", agent: "Agent", system: "System" };

function Details({ item }: { item: StoryItem }) {
  return <details className="raw">
    <summary>Technical record</summary>
    <pre>{JSON.stringify(item.events.map(({ seq, timestamp, type, attempt_id, business_key, payload }) =>
      ({ seq, type, timestamp, attempt_id, business_key, payload })), null, 2)}</pre>
  </details>;
}

function Item({ item }: { item: StoryItem }) {
  if (item.kind === "message" && item.speaker !== "system") {
    return <li className="story-item" data-kind="message">
      <span className="story-marker avatar" aria-hidden="true">{speakers[item.speaker!].charAt(0)}</span>
      <div className="bubble" data-speaker={item.speaker}>
        <span className="speaker">{speakers[item.speaker!]}</span>
        <p lang={item.gloss ? "hi-Latn" : undefined}>{item.title}</p>
        {item.gloss && <p className="gloss">{item.gloss}</p>}
        <Details item={item} />
      </div>
    </li>;
  }

  return <li className="story-item" data-kind={item.kind} data-tone={item.tone}>
    <span className="story-marker" aria-hidden="true"><Icon name={marker(item)} size={15} /></span>
    <div className="story-body">
      <div className="story-title">
        <p>{item.title}</p>
        {item.firewall && <span className="chip" data-tone={item.firewall === "ALLOW" ? "neutral" : "good"}>
          {item.firewall === "ALLOW" ? "Firewall allowed" : item.firewall === "BLOCK" ? "Firewall blocked" : "Deduplicated"}
        </span>}
      </div>
      {item.note && <p className="story-note">{item.note}</p>}
      {item.findings.map((finding) => <p key={finding} className="story-finding">Violation: {finding}</p>)}
      <Details item={item} />
    </div>
  </li>;
}

export function Story({ replay }: { replay?: Replay }) {
  const items = replay ? buildStory(replay.events, replay.evidence) : [];
  if (!items.length) {
    return <p className="empty">Run a replay to watch each request, decision and fault appear here in order.</p>;
  }
  return <ol className="story">
    {items.map((item) => <Item key={item.key} item={item} />)}
  </ol>;
}
