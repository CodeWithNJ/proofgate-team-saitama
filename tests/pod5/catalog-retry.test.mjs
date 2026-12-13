import assert from "node:assert/strict";
import test from "node:test";
import { ReadRequestTimeoutError, retryReadRequest } from "../../frontend/src/lib/retry-read.ts";

const policy = (overrides = {}) => ({
  attempts: 3,
  requestTimeoutMs: 100,
  totalTimeoutMs: 1000,
  baseDelayMs: 0,
  maxDelayMs: 0,
  retryOnError: () => true,
  ...overrides,
});

test("retries transient catalog failures within the attempt bound", async () => {
  let calls = 0;
  const retries = [];
  const result = await retryReadRequest(async () => {
    calls += 1;
    if (calls < 3) throw new TypeError("network unavailable");
    return "catalog";
  }, new AbortController().signal, policy({ onRetry: (attempt) => retries.push(attempt) }));

  assert.equal(result, "catalog");
  assert.equal(calls, 3);
  assert.deepEqual(retries, [2, 3]);
});

test("does not retry non-transient API failures", async () => {
  let calls = 0;
  const failure = new Error("not found");
  await assert.rejects(retryReadRequest(async () => {
    calls += 1;
    throw failure;
  }, new AbortController().signal, policy({ retryOnError: () => false })), failure);
  assert.equal(calls, 1);
});

test("aborts during backoff without starting another read", async () => {
  const controller = new AbortController();
  let calls = 0;
  const request = retryReadRequest(async () => {
    calls += 1;
    throw new TypeError("offline");
  }, controller.signal, policy({ baseDelayMs: 100, maxDelayMs: 100 }));
  setTimeout(() => controller.abort(), 5);

  await assert.rejects(request, { name: "AbortError" });
  assert.equal(calls, 1);
});

test("aborts an overlong attempt and can recover on a later read", async () => {
  let calls = 0;
  const result = await retryReadRequest((signal) => {
    calls += 1;
    if (calls > 1) return Promise.resolve("recovered");
    return new Promise((_, reject) => signal.addEventListener("abort", () => reject(signal.reason), { once: true }));
  }, new AbortController().signal, policy({ requestTimeoutMs: 5 }));

  assert.equal(result, "recovered");
  assert.equal(calls, 2);
});

test("stops after the configured number of failed reads", async () => {
  let calls = 0;
  await assert.rejects(retryReadRequest(async () => {
    calls += 1;
    throw new TypeError("offline");
  }, new AbortController().signal, policy({ attempts: 2 })));
  assert.equal(calls, 2);
});

test("enforces the total deadline before starting another read", async () => {
  let calls = 0;
  const request = retryReadRequest((signal) => {
    calls += 1;
    return new Promise((_, reject) => {
      signal.addEventListener("abort", () => reject(signal.reason), { once: true });
    });
  }, new AbortController().signal, policy({
    attempts: 3,
    requestTimeoutMs: 25,
    totalTimeoutMs: 30,
    baseDelayMs: 20,
    maxDelayMs: 20,
  }));

  await assert.rejects(request, ReadRequestTimeoutError);
  assert.equal(calls, 1);
});
