# PulseRisk — Next Task

## Product direction

Build PulseRisk as an end-to-end cryptocurrency market surveillance and incident-intelligence platform for BTCUSDT on Binance Spot.

The product is not a trading bot or price predictor. It should let an analyst explore market activity, review unusual observations, inspect evidence, search historical incidents and ask an AI analyst grounded questions about what happened.

**Current execution strategy:** complete the working product flow first, while keeping basic correctness checks in every change. Run the larger detection, retrieval and LLM evaluation programme once the end-to-end capabilities exist.

## Current workstream — Historical surveillance dashboard

Branch: `feature/historical-surveillance-timeline`

The current implementation slice:

- Expand candle and score history API limits to 20,000 records.
- Add a selectable 6-hour, 24-hour, 3-day, 7-day and all-history window.
- Plot BTCUSDT candles, volume and persisted raw anomaly scores on a shared time axis.
- Align each score to the close time of the candle used to calculate its features.
- Show the latest and peak raw scores plus the highest-scoring observations in the selected window.
- Anchor time windows to the latest stored observation, so historical review still works when live workers are stopped and data is stale.
- Clearly distinguish persisted database scores from the separate offline replay CSV.

The UI reads the existing PostgreSQL-backed API. It does not start workers, write scores or alerts, or treat raw scores as probabilities.

### Local validation

From the repository root:

```bash
pytest -q
ruff check .
```

Then validate the frontend:

```bash
cd frontend
npm run lint
npm run build
```

Start the FastAPI API and Vite frontend locally, open **Anomaly Monitor**, and verify each time window against the timestamps returned by the API. Confirm that the all-history view includes the full currently stored candle and score ranges.

Keep ingestion and detection workers stopped for this UI validation.

## Product completion sequence

### 1. Complete the surveillance dashboard

- Historical price, volume and anomaly-score timeline with time-window controls.
- Navigate from high-scoring observations into a focused market-time window.
- Improve the Overview, Anomaly Monitor, Alert Center and Investigation workflows.
- Add backend-owned monitoring status and lifecycle controls only after worker ownership, graceful shutdown and session boundaries are safe.
- Never imply that monitoring is active unless the backend confirms it.

### 2. Build structured incident intelligence

- Group related anomalous minute observations into market episodes.
- Persist event start/end, peak observation, severity, price range, OHLC, base/quote volume, buy/sell volume, trade activity, feature values and detector metadata.
- Preserve links back to the exact observations and source records.
- Calculate 5m, 15m and 1h post-event outcomes only after those horizons have elapsed.

### 3. Build historical market analytics

- Use PostgreSQL as the source of truth for all numeric market facts.
- Add query services for price action, volume expansion, volatility, trade activity and historical event comparisons.
- Return structured, timestamped results for the analyst; do not rely on vector similarity for exact numeric questions.

### 4. Add hybrid historical retrieval and RAG

- Retrieve incident records through structured SQL filters.
- Add semantic retrieval over incident summaries and approved research documents.
- Store source references and timestamps with retrieved material.
- Keep candles, scores and numeric outcomes in SQL; do not embed every one-minute candle as a document.

### 5. Integrate the LLM investigation analyst

- Answer analyst questions using structured market-data tools plus retrieved incident/document context.
- Generate evidence-backed incident summaries and historical comparisons.
- Separate observed facts, retrieved context and hypotheses.
- Link factual statements to the underlying records or documents.
- The LLM must never create or change detector scores, thresholds, alerts or source data.

### 6. Run comprehensive evaluations and hardening

- Detection and calibration behaviour, alert volume and incident grouping.
- Retrieval relevance, completeness and source traceability.
- LLM grounding, factual consistency, unsupported claims, latency and cost.
- API, worker lifecycle, restart, failure and data-integrity behaviour.
- End-to-end usability and reproducibility.

Basic tests, linting and data-safety checks remain required throughout development; only the broader evaluation programme is deferred until the full workflow exists.

### 7. Deployment and portfolio release

- Deployment configuration, environment handling, logs and health checks.
- Updated README, architecture diagram, screenshots and reproducible demo.
- Explicit limitations and measured evaluation results.
- No unsupported claims about prediction, manipulation detection or production readiness.

## Working rules

- Work in small feature branches and reviewable pull requests.
- Inspect existing code and API contracts before changing them.
- Never invent configuration values, credentials or local test results.
- Do not write historical replay scores into production tables just to populate the dashboard.
- Keep source data immutable during historical review.
- Do not run long-lived market workers unnecessarily.
- State clearly what is implemented, what is planned and what has actually been tested.
