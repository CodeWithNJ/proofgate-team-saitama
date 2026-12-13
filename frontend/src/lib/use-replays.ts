"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, createRun, createSession, getEvidence, openEvents, requestAdaptionAnalysis } from "./api";
import type { AdaptionAnalysis, Case, Event, Evidence, Run, SessionCreated } from "./contracts";
import { readEventStream, StreamProtocolError } from "./event-stream";

export type ReplayMode = "raw" | "protected";
export type Replay = { run: Run; events: Event[]; evidence?: Evidence };
export type Replays = Partial<Record<ReplayMode, Replay>>;

function describe(error: unknown) {
  if (error instanceof ApiError && error.status === 401) {
    return "The synthetic session expired or is no longer available. Start a new session to run again.";
  }
  if (error instanceof ApiError || error instanceof StreamProtocolError) return error.message;
  return "Unable to reach the ProofGate API. Check the connection and try again.";
}

function wait(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    if (signal.aborted) {
      reject(signal.reason);
      return;
    }
    function abort() {
      clearTimeout(timer);
      reject(signal.reason);
    }
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", abort);
      resolve();
    }, ms);
    signal.addEventListener("abort", abort, { once: true });
  });
}

function retryable(error: unknown) {
  return !(error instanceof StreamProtocolError) && (!(error instanceof ApiError) || error.status >= 500);
}

export function useReplays() {
  const session = useRef<SessionCreated | null>(null);
  const operation = useRef<AbortController | null>(null);
  const analysisOperation = useRef<AbortController | null>(null);
  const [runs, setRuns] = useState<Replays>({});
  const [message, setMessage] = useState("");
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState<ReplayMode | null>(null);
  const [analysisBusy, setAnalysisBusy] = useState(false);
  const [analysisFailure, setAnalysisFailure] = useState("");
  const [adaptionReports, setAdaptionReports] = useState<Partial<Record<ReplayMode, AdaptionAnalysis>>>({});
  const [activeSession, setActiveSession] = useState(false);

  useEffect(() => () => {
    operation.current?.abort();
    analysisOperation.current?.abort();
  }, []);

  function publish(mode: ReplayMode, replay: Replay, signal: AbortSignal) {
    if (!signal.aborted) setRuns((current) => ({ ...current, [mode]: replay }));
  }

  async function track(
    credentials: SessionCreated,
    mode: ReplayMode,
    initial: Replay,
    signal: AbortSignal,
  ) {
    let replay = initial;
    let terminal = replay.events.at(-1)?.type === "run_finished";
    if (!terminal) {
      for (let attempt = 0; attempt < 5; attempt += 1) {
        if (attempt > 0) {
          setMessage("Reconnecting to the event stream…");
          await wait(400 * 2 ** (attempt - 1), signal);
        }
        try {
          const cursor = replay.events.at(-1)?.seq ?? 0;
          const response = await openEvents(credentials, replay.run.run_id, cursor, signal);
          setMessage("Receiving run events");
          terminal = await readEventStream(response, replay.run, cursor, (event) => {
            replay = { ...replay, events: [...replay.events, event] };
            publish(mode, replay, signal);
          });
          if (terminal) break;
        } catch (error) {
          if (signal.aborted || !retryable(error) || attempt === 4) throw error;
        }
      }
    }
    if (!terminal) {
      throw new StreamProtocolError("The event stream closed before the terminal event. Resume from the last event.");
    }

    setMessage("Loading recorded SQLite evidence…");
    const evidence = await getEvidence(credentials, replay.run.run_id, signal);
    const finish = replay.events.at(-1);
    if (evidence.run_id !== replay.run.run_id ||
        evidence.verdict !== finish?.payload.verdict ||
        evidence.evidence_complete !== finish?.payload.evidence_complete) {
      throw new StreamProtocolError("The recorded evidence does not match the terminal event.");
    }
    publish(mode, { ...replay, evidence }, signal);
    setMessage("SQLite evidence loaded");
  }

  async function execute(mode: ReplayMode, work: (signal: AbortSignal) => Promise<void>) {
    if (operation.current) return false;
    const controller = new AbortController();
    operation.current = controller;
    setBusy(mode);
    setFailure("");
    try {
      await work(controller.signal);
      return !controller.signal.aborted;
    } catch (error) {
      if (!controller.signal.aborted) {
        setMessage("");
        setFailure(describe(error));
      }
      return false;
    } finally {
      if (operation.current === controller) {
        operation.current = null;
        setBusy(null);
      }
    }
  }

  function start(mode: ReplayMode, scenario: Case, seed: number) {
    setAdaptionReports((current) => ({ ...current, [mode]: undefined }));
    setAnalysisFailure("");
    return execute(mode, async (signal) => {
      let credentials = session.current;
      if (!credentials || new Date(credentials.expires_at).getTime() <= Date.now()) {
        setMessage("Opening a synthetic session…");
        credentials = await createSession(signal);
        session.current = credentials;
        setActiveSession(true);
      }
      setMessage("Starting the " + mode + " replay…");
      const run = await createRun(credentials, {
        case_id: scenario.case_id, mode, execution: "replay", seed,
      }, signal);
      if (run.case_id !== scenario.case_id || run.mode !== mode || run.seed !== seed ||
          run.session_id !== credentials.session_id || run.execution !== "replay") {
        throw new StreamProtocolError("The accepted run does not match the selected replay.");
      }
      const replay: Replay = { run, events: [] };
      publish(mode, replay, signal);
      await track(credentials, mode, replay, signal);
    });
  }

  function resume(mode: ReplayMode) {
    const replay = runs[mode];
    const credentials = session.current;
    if (!replay || replay.evidence || !credentials) return;
    if (replay.run.session_id !== credentials.session_id) {
      setFailure("This run belongs to an earlier session. Start a new replay to load evidence.");
      return;
    }
    return execute(mode, (signal) => track(credentials, mode, replay, signal));
  }

  function resetSession() {
    if (operation.current) return;
    analysisOperation.current?.abort();
    analysisOperation.current = null;
    session.current = null;
    setActiveSession(false);
    setRuns({});
    setMessage("");
    setFailure("");
    setAnalysisBusy(false);
    setAnalysisFailure("");
    setAdaptionReports({});
  }

  function analyze(mode: ReplayMode) {
    if (analysisOperation.current) return;
    const credentials = session.current;
    const replay = runs[mode];
    if (!credentials || !replay?.evidence) {
      setAnalysisFailure("Run a replay and load its evidence before requesting an Adaption summary.");
      return;
    }
    const controller = new AbortController();
    analysisOperation.current = controller;
    setAnalysisBusy(true);
    setAnalysisFailure("");
    void requestAdaptionAnalysis(credentials, replay.run.run_id, controller.signal).then((report) => {
      if (!controller.signal.aborted && session.current === credentials && report.run_id === replay.run.run_id) {
        setAdaptionReports((current) => ({ ...current, [mode]: report }));
      }
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setAnalysisFailure(describe(error));
    }).finally(() => {
      if (analysisOperation.current === controller) {
        analysisOperation.current = null;
        setAnalysisBusy(false);
      }
    });
  }

  return { runs, message, failure, busy, activeSession, start, resume, resetSession,
    analyze, analysisBusy, analysisFailure, adaptionReports };
}
