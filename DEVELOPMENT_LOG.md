# PulseRisk — Development Log

This log records the current implementation baseline. Update it when a meaningful feature, architectural decision, or validation milestone is completed.

## Repository baseline

- Repository: `sethu6332/PulseRisk`
- Main branch initial implementation commit: `69413b4` (the commit reported after the first public push).
- The repository contains the Python backend, React frontend, Alembic migrations, scripts and tests.
- The React dashboard is in early implementation; it is not yet a complete surveillance terminal.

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
- React + Vite frontend.
- Plotly candlestick and volume chart.
- Overview API polling every 10 seconds.
- Market-price card uses the latest persisted trade price and timestamp; chart uses finalized candles.

## Known gaps and caveats

1. No dashboard-owned monitoring lifecycle exists yet. Ingestion and detection are separate scripts; the API has no start/stop/status endpoints.
2. The feature processor always selects the latest 61 finalized candles. Detection has no explicit active-session timestamp filter. A restart/session boundary must be implemented carefully so an old unprocessed feature cannot be scored as a new event.
3. A new ingestion instance skips the inter-session trade-ID gap by starting its ID baseline at the first received live trade. Gaps after that are still recoverable. Decide and document how WebSocket reconnect gaps should be treated in live-only mode.
4. Frontend sidebar navigation currently changes the selected page heading, but all selections render the same Overview content.
5. The UI uses an early dark theme; `index.css` still contains Vite starter globals that should be reconciled with `App.css`.
6. The alerts GET endpoint exists, but complete analyst workflows, status mutation controls and an investigation page are not yet represented in the frontend.
7. The README is stale: it still refers to Streamlit and claims LLM capabilities that are not present as a completed integrated feature in the checked-in application code.
8. Alert cutoffs and model quality have not been fully validated against labelled historical market events. Anomaly scores are not evidence of manipulation or trading opportunity.
9. The frontend currently targets the local FastAPI URL by default. Deployment and production authentication/authorization are not implemented.

## Previously reported local validation

In the earlier development session, the project was reported to have:
- 139 pytest tests passing.
- Ruff checks passing.
- `alembic check` reporting no new upgrade operations.

Re-run these checks in the current local checkout before relying on them as the present validation state.

## Development workflow

- Use feature branches for meaningful changes.
- Inspect related files and tests before changing an interface or module.
- Make small, reviewable commits.
- Run targeted tests first, then the full test suite and Ruff.
- For GitHub-based changes, create a branch and pull request rather than silently changing `main`.
- Keep the local Mac as the execution environment for PostgreSQL, Binance ingestion, model processing and browser verification.
