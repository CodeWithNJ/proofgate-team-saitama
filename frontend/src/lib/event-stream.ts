import type { Event, Run } from "./contracts";

const eventTypes: ReadonlySet<string> = new Set<Event["type"]>([
  "run_started", "message", "tool_requested", "firewall_decision", "chaos_injected",
  "tool_result", "reconciliation", "confirmation", "snapshot", "violation", "run_finished",
]);

export class StreamProtocolError extends Error {}

function decodeFrame(lines: string[], run: Run): Event | undefined {
  let id = "";
  let name = "";
  const content: string[] = [];
  for (const line of lines) {
    if (line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    const value = (colon === -1 ? "" : line.slice(colon + 1)).replace(/^ /, "");
    if (field === "id") id = value;
    if (field === "event") name = value;
    if (field === "data") content.push(value);
  }
  if (content.length === 0) return;
  if (name !== "proofgate") throw new StreamProtocolError("The server sent an unexpected event type.");

  let event: Event;
  try {
    event = JSON.parse(content.join("\n")) as Event;
  } catch {
    throw new StreamProtocolError("The server sent an unreadable event.");
  }
  if (!event || event.run_id !== run.run_id || event.execution !== run.execution ||
      String(event.seq) !== id || !Number.isSafeInteger(event.seq) || event.seq < 1 ||
      !eventTypes.has(event.type) || typeof event.timestamp !== "string" ||
      !event.payload || typeof event.payload !== "object" || Array.isArray(event.payload)) {
    throw new StreamProtocolError("The event does not match this replay.");
  }

  return event;
}

export async function readEventStream(
  response: Response,
  run: Run,
  after: number,
  onEvent: (event: Event) => void,
): Promise<boolean> {
  if (!response.body || !response.headers.get("Content-Type")?.toLowerCase().startsWith("text/event-stream")) {
    throw new StreamProtocolError("The server did not provide an event stream.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let cursor = after;
  let buffer = "";
  let frame: string[] = [];
  try {
    while (true) {
      const chunk = await reader.read();
      buffer += decoder.decode(chunk.value, { stream: !chunk.done });
      let newline = buffer.indexOf("\n");
      while (newline !== -1) {
        const line = buffer.slice(0, newline).replace(/\r$/, "");
        buffer = buffer.slice(newline + 1);
        if (line) {
          frame.push(line);
        } else {
          const event = decodeFrame(frame, run);
          frame = [];
          if (event && event.seq > cursor) {
            if (event.seq !== cursor + 1) throw new StreamProtocolError("The event stream has a gap.");
            cursor = event.seq;
            onEvent(event);
            if (event.type === "run_finished") return true;
          }
        }
        newline = buffer.indexOf("\n");
      }
      if (chunk.done) return false;
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
