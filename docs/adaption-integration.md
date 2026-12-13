# Optional Adaption integration

ProofGate can request one short, post-run commentary from Adaption for a completed run. The model sees only a bounded JSON summary of the synthetic case, deterministic verdict, finding codes/severities, SQLite row-change counts, and legitimate-operation counts. Conversation text, row values, tool arguments and the session bearer are excluded. The backend authenticates the external request with its server-only Adaption API key. The call has no model tools, memory or response storage enabled. Its output is shown as advisory text and is never used to calculate or change evidence, verdicts, firewall decisions, or SQLite state.

The backend sends a single HTTPS `POST` to Adaption's Responses API. Set `ADAPTION_API_KEY` only in the backend's secret environment (for the public service, the Render service environment). Do not put it in `NEXT_PUBLIC_*`, a browser, a committed file, or logs. The default model is `qwen3.5-397b`, matching the official Adaption Responses quickstart. Each run is reserved atomically before the request; repeats return the stored response, concurrent calls do not create extra provider requests, and failed attempts are not retried automatically.

To exercise it locally, set the environment variable in the shell that starts the backend, finish a replay, and press **Ask Adaption to summarize** in Mission Control. This makes one external model request and may consume account usage. If the key is absent, the endpoint returns a clear unavailable response and replay remains unaffected.

Status at this release checkpoint: adapter and offline tests are under integration; no Adaption key has been supplied, so no live provider response or public Adaption-enabled deployment is claimed.
