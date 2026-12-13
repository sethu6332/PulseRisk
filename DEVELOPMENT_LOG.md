# PulseRisk — Development Log

This log records the current implementation baseline. Update it when a meaningful feature, architectural decision, or validation milestone is completed.

## Repository baseline

- Repository: `sethu6332/PulseRisk`
- Main branch initial implementation commit: `69413b4` (the commit reported after the first public push).
- The repository contains the Python backend, React frontend, Alembic migrations, scripts and tests.
- The React dashboard now has five functional page views; monitoring lifecycle control and alert acknowledgement/resolution UI remain incomplete.

## Implemented backend capabilities

### Market ingestion and storage

- Binance Spot raw trade WebSocket client.
- Trade-event parser and validation.
- Async SQLAlchemy/PostgreSQL persistence with duplicate-safe trade insertion.
- WebSocket reconnection support.
- Trade-ID gap detection and historical gap recovery after an ingestion instance has established its first trade baseline.
- New ingestion instance starts with `last_trade_id = None`, avoiding a full backfill from the previous database trade when a new process/session starts.

### Market processing and features

- 1-minute OHLCV candle aggregation from raw trades.
- Derived 5-minute, 15-minute and 1-hour candles.
- Finalization of candles after their interval ends.
- Feature computation from the latest 61 consecutive finalized 1-minute candles.
- Versioned feature persistence.

### Anomaly detection and alerts

- PySAD Online Isolation Forest wrapper.
- In-memory online detector and calibrator state.
- Historical feature bootstrap for the detector.
- Historical raw-score bootstrap for conformal calibration.
- Raw score persistence.
- Conformal score calibration and threshold-based anomaly candidate classification.
- Medium/high/critical severity mapping.
- Persistent market alerts with structured investigation evidence.
- Alert repository and lifecycle integration tests.

### API and frontend

- FastAPI health, overview, candles, scores and alerts GET endpoints.
- CORS configured for localhost Vite origins.
- React + Vite frontend with a responsive dark market-surveillance shell.
- Five functional dashboard pages: Overview, Live Surveillance, Anomaly Monitor, Alert Center and Investigation.
- Overview polls live persisted market overview and finalized candles from the local API.
- Anomaly Monitor displays persisted raw score history.
- Alert Center filters persisted alerts by lifecycle status.
- Investigation displays stored alert evidence and feature snapshots.
- Live Surveillance documents the planned lifecycle but correctly leaves Start/Stop unavailable until backend control routes exist.
- Added a GitHub Actions frontend workflow for dependency installation, ESLint and production build.

## Known gaps and caveats

1. No dashboard-owned monitoring lifecycle exists yet. Ingestion and detection are separate scripts; the API has no start/stop/status endpoints.
2. The feature processor always selects the latest 61 finalized candles. Detection has no explicit active-session timestamp filter. A restart/session boundary must be implemented carefully so an old unprocessed feature cannot be scored as a new event.
3. A new ingestion instance skips the inter-session trade-ID gap by starting its ID baseline at the first received live trade. Gaps after that are still recoverable. Decide and document how WebSocket reconnect gaps should be treated in live-only mode.
4. The dashboard has five real page views, but alert acknowledgement/resolution controls are not implemented in the UI or exposed as API mutation routes.
5. Investigation displays stored evidence only. No PulseRisk LLM analyst, alert explanation or grounded RAG workflow is integrated yet.
6. The README is stale: it still refers to Streamlit and claims LLM capabilities that are not present as a completed integrated feature in the checked-in application code.
7. Alert cutoffs and model quality have not been fully validated against labelled historical market events. Anomaly scores are not evidence of manipulation or trading opportunity.
8. The frontend currently targets the local FastAPI URL by default. Deployment and production authentication/authorization are not implemented.
9. Plotly contributes a large production JavaScript bundle. The frontend build succeeds, but a chunk-size advisory remains; lazy loading/code splitting should be considered.

## Previously reported local validation

In the earlier development session, the project was reported to have:
- 139 pytest tests passing.
- Ruff checks passing.
- `alembic check` reporting no new upgrade operations.

Re-run these checks in the current local checkout before relying on them as the present validation state. In the dashboard feature branch, the user also ran `npm run lint` with no warnings/errors and `npm run build` successfully. Vite emitted a non-fatal large-chunk advisory (about 4.9 MB uncompressed output for the main JS bundle).

## Development workflow

- Use feature branches for meaningful changes.
- Inspect related files and tests before changing an interface or module.
- Make small, reviewable commits.
- Run targeted tests first, then the full test suite and Ruff.
- For GitHub-based changes, create a branch and pull request rather than silently changing `main`.
- Keep the local Mac as the execution environment for PostgreSQL, Binance ingestion, model processing and browser verification.

## Evidence-grounded assistant extension

Extended the existing LangGraph with validated multi-tool planning, structured
thread references, deterministic market reports and current-file verification
for project and research results. The React header reflects the backend mode.
Baseline remains available. No market schema, detector, ingestion or alert
generation changes were required. See docs/UNIFIED_ASSISTANT.md for contracts,
startup, embedding setup, data coverage and retention limitations.

## Live surveillance startup context

The four Live Surveillance workers start manually. Kline ingestion checks
the 60 one-minute slots immediately preceding its first eligible live candle.
The check runs alongside the WebSocket and waits until the preceding minute
has closed. Only missing or provisional slots receive finalized Binance REST
candles. The existing candle processor refreshes the affected rollups.
The worker retries incomplete history up to twice and displays context status.
If REST is unavailable, ingestion continues and features wait for a contiguous
61-candle window. Stopping ingestion also cancels its pending context request.

The feature processor uses the later of its own start boundary and the latest
ingestion start boundary. This keeps historical context out of the live scoring
path even when ingestion restarts independently of feature processing.
