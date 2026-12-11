# PulseRisk — Next Task

## Current priority: implement dashboard-owned monitoring lifecycle

The React dashboard now has five functional page views and is connected to the current FastAPI GET endpoints. The frontend branch passed local `npm run lint` with no warnings/errors and `npm run build` successfully. The build still emits a non-fatal large-chunk advisory due largely to Plotly.

Keep the ingestion and detection workers stopped while implementing and testing the backend controller. The user reported laptop heating when both long-running workers were active.

### Task 1 — Monitoring lifecycle controller

Implement a backend-owned monitoring lifecycle, preferably as a dedicated service with explicit state and task ownership:

- `POST /api/system/start`
- `POST /api/system/stop`
- `GET /api/system/status`

Requirements:
1. Start ingestion and detection under one controller-owned monitoring session.
2. Reject duplicate starts and report clear component states.
3. Stop both workers gracefully and close resources cleanly.
4. Ensure FastAPI shutdown also stops any active session.
5. Do not launch uncontrolled subprocesses from browser code.
6. Make worker failures visible in the status response and allow safe recovery/restart.
7. Add unit and integration tests for start, duplicate start, stop, worker failure and app shutdown.

#### Session semantics — correctness-critical

- Do not backfill trades missed before a new monitoring session starts.
- Preserve prior PostgreSQL records.
- Historical feature and score records may seed detector/calibrator baselines.
- Only feature observations produced during the active session may generate new scores and alerts.
- Do not process an old unprocessed feature from a previous session as a delayed live alert.
- Treat an in-session WebSocket reconnect gap differently from the time when PulseRisk was fully stopped.
- Test these boundaries before enabling dashboard Start/Stop.

### Task 2 — Connect the Live Surveillance page to controller APIs

After the controller is tested:
- Enable Start and Stop buttons.
- Poll `GET /api/system/status`.
- Show ingestion, candle, feature and detection worker states separately.
- Display session start time and latest processed event time.
- Clearly distinguish idle, starting, running, stopping, failed and disconnected states.

### Task 3 — Complete alert operations

- Add safe acknowledgement and resolution API routes, with validation and tests.
- Add corresponding UI controls to Alert Center.
- Preserve the evidence snapshot and alert audit timestamps.
- Ensure repeated state transitions are handled idempotently or rejected clearly.

### Task 4 — Improve frontend performance

- Lazy-load Plotly/MarketChart so other dashboard pages do not need the full plotting bundle at initial load.
- Re-run `npm run lint` and `npm run build`.
- Confirm the chunk-size advisory is reduced or document why it remains.

### Task 5 — LLM analyst integration

LLM integration should follow reliable deterministic detection and evidence:
- Explain an existing alert from stored evidence.
- Summarize observed market conditions.
- Answer analyst questions using alert evidence and retrieved market knowledge (RAG).
- Separate observed facts, retrieved context and hypotheses.
- Never let the LLM create or alter the underlying ML anomaly score.
- Evaluate factual grounding, consistency, no-causation claims, latency and cost.

### Task 6 — Repository hygiene

Update `README.md` to reflect the current React + Vite frontend, current API setup and implemented features. Remove outdated Streamlit references unless they describe historical work.

## Immediate next action

Inspect the existing ingestion and detection worker lifecycle, database session handling and feature/detection processors together. Design the controller and session boundary before writing code. Do not start the live workers during UI-only work.
