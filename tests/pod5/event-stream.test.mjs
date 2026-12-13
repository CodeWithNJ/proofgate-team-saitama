import assert from "node:assert/strict";
import test from "node:test";
import { readEventStream, StreamProtocolError } from "../../frontend/src/lib/event-stream.ts";

const run = { run_id: "fixture-run", execution: "replay" };
const encoder = new TextEncoder();

function frame(seq, type, payload = {}, runId = run.run_id) {
  const event = { run_id: runId, execution: "replay", seq, type, timestamp: "2026-12-13T09:30:00Z", payload };
  return "id: " + seq + "\r\nevent: proofgate\r\ndata: " + JSON.stringify(event) + "\r\n\r\n";
}

function stream(...chunks) {
  return new Response(new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(chunk);
      controller.close();
    },
  }), { headers: { "Content-Type": "text/event-stream; charset=utf-8" } });
}

test("handles chunked UTF-8, heartbeat comments, resume cursor, and a terminal event", async () => {
  const bytes = encoder.encode(": heartbeat\r\n\r\n" + frame(3, "message", { text: "₹" }) +
    frame(4, "message", { text: "Refund ₹18,000" }) + frame(5, "run_finished"));
  const chunks = Array.from(bytes, (byte) => Uint8Array.of(byte));
  const events = [];
  const terminated = await readEventStream(stream(...chunks), run, 3, (event) => events.push(event));
  assert.equal(terminated, true);
  assert.deepEqual(events.map(({ seq }) => seq), [4, 5]);
  assert.equal(events[0].payload.text, "Refund ₹18,000");
});

test("reports a disconnected stream and preserves the events received before it closed", async () => {
  const events = [];
  const terminated = await readEventStream(stream(encoder.encode(frame(1, "run_started"))), run, 0,
    (event) => events.push(event.seq));
  assert.equal(terminated, false);
  assert.deepEqual(events, [1]);
});

test("rejects gaps and events belonging to another run", async () => {
  await assert.rejects(readEventStream(stream(encoder.encode(frame(4, "run_finished"))), run, 2, assert.fail),
    StreamProtocolError);
  await assert.rejects(readEventStream(stream(encoder.encode(frame(1, "run_finished", {}, "another-run"))),
    run, 0, assert.fail), StreamProtocolError);
});
