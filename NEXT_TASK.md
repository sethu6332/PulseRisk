# PulseRisk — Next Task

## Current priority: finish the React dashboard shell

Keep the ingestion and detection workers stopped while doing UI-only work. The user reported laptop heating when both long-running workers were active.

### Task 1 — Make the dashboard a real multi-page application

Current files:
- `frontend/src/App.jsx`
- `frontend/src/App.css`
- `frontend/src/index.css`
- `frontend/src/components/MarketChart.jsx`
- `frontend/src/services/api.js`

Current state:
- Sidebar labels exist for Overview, Live Surveillance, Anomaly Monitor, Alert Center and Investigation.
- Only Overview content is rendered. Clicking another nav item changes the heading but not the page body.
- Overview fetches BTCUSDT overview and 180 finalized 1-minute candles from FastAPI every 10 seconds.
- Market price is sourced from latest trade price; the chart is sourced from candle records.
- The page has an early dark theme and Vite starter global styles remain in `index.css`.

Acceptance criteria:
1. Build separate page components or clear page renderers for each navigation item.
2. Keep Overview connected to its existing API contract; don't invent new backend response fields.
3. Build meaningful empty/loading states for pages whose API support is not complete.
4. Ensure the layout is responsive and remove conflicting Vite starter styles.
5. Keep the UI work independent of the live ingestion/detection workers.
6. Run `npm run lint` and `npm run build` locally.

### Task 2 — Monitoring lifecycle controller (after UI shell)

Implement a backend-owned monitoring lifecycle:
- `POST /api/system/start`
- `POST /api/system/stop`
- `GET /api/system/status`

The controller should own ingestion and detection task lifetimes, reject duplicate starts, stop gracefully, report component health and stop cleanly during API shutdown. Do not launch subprocesses from browser code.

Session semantics are important:
- Do not backfill the trades missed before a new monitoring session starts.
- Preserve prior PostgreSQL records.
- Historical feature and score records may be used to seed the detector/calibrator baseline.
- Only features belonging to the active session should generate new scores/alerts.
- Do not process an old unprocessed feature from a previous session as a delayed live alert.
- Keep the current in-session gap-recovery policy explicit. A WebSocket reconnect during one active session is different from starting a new session after the application was stopped.
- Test these boundaries before enabling the controller.

### Task 3 — Complete alert and investigation UX

- Display open/acknowledged/resolved alerts from the existing alerts endpoint.
- Add safe status mutation endpoints and tests if the backend repository methods support them.
- Link an alert to structured evidence from the investigation snapshot.
- Provide clear timestamps, score semantics and explanatory limitations.

### Task 4 — LLM analyst integration

LLM integration is planned after deterministic detection and evidence are reliable:
- Explain an existing alert from stored evidence.
- Summarize the observed market conditions.
- Answer analyst questions using alert evidence and retrieved market knowledge (RAG).
- Separate observed facts, retrieved context and hypotheses.
- Never let the LLM create or alter the underlying ML anomaly score.
- Add evaluations for factual grounding, consistency, refusal to claim causation, latency and cost.

## Immediate next action

Inspect the current full `App.css` and `index.css`, then implement the separate page rendering and responsive dashboard shell on a feature branch. Do not start the live workers for this UI task.
