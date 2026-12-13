export class ReadRequestTimeoutError extends Error {
  constructor() {
    super("The API request took too long.");
    this.name = "ReadRequestTimeoutError";
  }
}

export type ReadRetryPolicy = {
  attempts: number;
  requestTimeoutMs: number;
  totalTimeoutMs: number;
  baseDelayMs: number;
  maxDelayMs: number;
  retryOnError: (error: unknown) => boolean;
  onRetry?: (nextAttempt: number) => void;
};

function abortError(signal: AbortSignal) {
  return signal.reason ?? new DOMException("The operation was aborted.", "AbortError");
}

function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(abortError(signal));
      return;
    }

    const timer = setTimeout(() => {
      signal.removeEventListener("abort", abort);
      resolve();
    }, ms);
    function abort() {
      clearTimeout(timer);
      reject(abortError(signal));
    }
    signal.addEventListener("abort", abort, { once: true });
  });
}

/** Retry a safe read with per-attempt and overall deadlines. */
export async function retryReadRequest<T>(
  request: (signal: AbortSignal) => Promise<T>,
  signal: AbortSignal,
  policy: ReadRetryPolicy,
): Promise<T> {
  const deadline = Date.now() + policy.totalTimeoutMs;

  for (let attempt = 0; attempt < policy.attempts; attempt += 1) {
    if (signal.aborted) throw abortError(signal);
    const remainingMs = deadline - Date.now();
    if (remainingMs <= 0) throw new ReadRequestTimeoutError();

    const attemptController = new AbortController();
    let timedOut = false;
    const forwardAbort = () => attemptController.abort(abortError(signal));
    signal.addEventListener("abort", forwardAbort, { once: true });
    const timer = setTimeout(() => {
      timedOut = true;
      attemptController.abort(new ReadRequestTimeoutError());
    }, Math.min(policy.requestTimeoutMs, remainingMs));

    try {
      return await request(attemptController.signal);
    } catch (error) {
      if (signal.aborted) throw abortError(signal);
      if (!timedOut && !policy.retryOnError(error)) throw error;
      if (attempt + 1 >= policy.attempts) throw error;

      policy.onRetry?.(attempt + 2);
      const delayMs = Math.min(
        policy.maxDelayMs,
        policy.baseDelayMs * 2 ** attempt,
        Math.max(0, deadline - Date.now()),
      );
      await wait(delayMs, signal);
    } finally {
      clearTimeout(timer);
      signal.removeEventListener("abort", forwardAbort);
    }
  }

  throw new ReadRequestTimeoutError();
}
