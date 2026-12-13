import type { AdaptionAnalysis, CaseList, ErrorEnvelope, Evidence, Run, RunCreate, SessionCreated } from "./contracts";

const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

async function request(
  path: string,
  signal: AbortSignal,
  options?: { session?: SessionCreated; body?: Record<string, unknown> },
) {
  const headers = new Headers();
  if (options?.session) headers.set("Authorization", "Bearer " + options.session.session_token);
  if (options?.body) headers.set("Content-Type", "application/json");

  const response = await fetch(apiBase + path, {
    method: options?.body ? "POST" : "GET",
    headers,
    body: options?.body ? JSON.stringify(options.body) : undefined,
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
    signal,
  });

  if (!response.ok) {
    const problem = await response.json().catch(() => null) as ErrorEnvelope | null;
    throw new ApiError(response.status, problem?.error?.message ?? "API request failed (HTTP " + response.status + ").");
  }
  return response;
}

function sessionPath(session: SessionCreated) {
  return "/api/v1/sessions/" + encodeURIComponent(session.session_id);
}

function runPath(session: SessionCreated, runId: string) {
  return sessionPath(session) + "/runs/" + encodeURIComponent(runId);
}

export async function listCases(signal: AbortSignal): Promise<CaseList> {
  return (await request("/api/v1/cases", signal)).json();
}

export async function createSession(signal: AbortSignal): Promise<SessionCreated> {
  return (await request("/api/v1/sessions", signal, { body: { domain: "fintech" } })).json();
}

export async function createRun(session: SessionCreated, input: RunCreate, signal: AbortSignal): Promise<Run> {
  return (await request(sessionPath(session) + "/runs", signal, { session, body: input })).json();
}

export function openEvents(session: SessionCreated, runId: string, after: number, signal: AbortSignal) {
  return request(runPath(session, runId) + "/events?after=" + after, signal, { session });
}

export async function getEvidence(session: SessionCreated, runId: string, signal: AbortSignal): Promise<Evidence> {
  return (await request(runPath(session, runId) + "/evidence", signal, { session })).json();
}

export async function requestAdaptionAnalysis(
  session: SessionCreated,
  runId: string,
  signal: AbortSignal,
): Promise<AdaptionAnalysis> {
  return (await request(runPath(session, runId) + "/analysis/adaption", signal, { session, body: {} })).json();
}
