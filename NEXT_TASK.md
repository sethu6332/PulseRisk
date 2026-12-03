# PulseRisk — Next Task

## Current direction

Build PulseRisk as an adaptive cryptocurrency market-surveillance and incident-intelligence platform. It is not a trading bot or a price-prediction product.

The agreed development sequence is:

1. Establish and maintain a reproducible project baseline.
2. Build a chronological, no-lookahead historical replay engine.
3. Correct and evaluate anomaly scoring, calibration and online-learning policies.
4. Implement adaptive alert-volume management and market-event grouping.
5. Build structured historical incident records and delayed outcome measurements.
6. Add hybrid structured/semantic retrieval for historical incidents.
7. Integrate a grounded LLM investigation analyst.
8. Add the live monitoring controller, operational dashboard improvements, deployment and final validation.

Work one milestone at a time. Do not introduce an LLM, multi-agent framework, price-prediction model, or additional exchange before the detection and evaluation foundation is defensible.

## Current milestone: 1 — Chronological replay engine

### First replay baseline (branch: feature/chronological-replay)

The first implementation adds:

- `src/pulserisk/replay.py` — in-memory replay dataset construction, candle-gap segmentation, feature-window reconstruction and chronological raw-score replay.
- `scripts/replay_detection.py` — read-only PostgreSQL candle loader, replay runner, JSON summary and optional local CSV output.
- `tests/test_replay.py` — unit tests for segmentation, window construction, warm-up, chronological scoring and gap handling.

### Replay rules

1. Use finalized Binance Spot 1-minute candles for the selected symbol.
2. Build features in memory with the existing `compute_market_features()` function over 61 consecutive candles.
3. Never create a feature window across a missing-candle gap. Never forward-fill or synthesize missing observations.
4. For this first baseline, preserve detector state across a data gap while emitting no observations during the gap. This is an explicit replay assumption to revisit in later experiments.
5. Bootstrap the first 2,048 reconstructed feature observations, matching the current default detector window.
6. Score each later observation once using the existing score-before-update `OnlineMarketDetector.process()` interface.
7. Record raw detector scores only. Calibration and alert generation are deliberately excluded until the calibration methodology is corrected and validated.
8. Do not write features, model scores or alerts to PostgreSQL. The optional CSV is a local replay artifact.

### Current historical dataset inspected

As of the initial audit, BTCUSDT had:

- 11,253 finalized 1-minute candles.
- Two contiguous candle segments: 11,165 candles and 88 candles.
- 33 missing one-minute candle slots between the segments.
- 11,133 reconstructable feature windows: 11,105 in the first segment and 28 in the second.
- 10,277 persisted feature records and 8,229 persisted model-score records.
- The first 2,048 persisted features have no model score; all 8,229 later persisted features have one.

The replay should therefore generate 11,133 feature observations, bootstrap 2,048 and score 9,085 observations. These are expected counts from the inspected snapshot, not a claim that the replay has already passed locally.

### Local validation required

Fetch the feature branch, then run:

```bash
git fetch origin
git switch feature/chronological-replay
pytest -q tests/test_replay.py
ruff check src/pulserisk/replay.py scripts/replay_detection.py tests/test_replay.py
pytest -q
ruff check .
```

After tests pass, execute the first BTCUSDT replay:

```bash
python scripts/replay_detection.py \
  --symbol BTCUSDT \
  --warmup-samples 2048 \
  --output /tmp/pulserisk_btcusdt_raw_scores.csv
```

Check that the report shows 11,133 reconstructed feature observations, 2,048 warm-up observations, 9,085 raw scores and one 33-minute candle-data gap. Investigate any mismatch before moving on. Keep the ingestion and detection workers stopped during replay work.

## Next milestone: 2 — Detection and calibration evaluation

After the replay baseline is validated:

- Audit the exact score semantics and update order of PySAD `OnlineIsolationForest`.
- Implement a past-only calibration method where the current score is compared only with scores available before it.
- Compare fixed calibration, rolling past-only calibration and adaptive candidates.
- Compare online learning policies, including learning from every point and controlled handling of flagged observations.
- Preserve model/calibrator state and configuration for reproducibility.
- Measure alert frequency, score distributions, stability across regimes and injected-anomaly detection power.
- Do not describe a 0.99 threshold as a guaranteed false-alert probability or daily alert budget.

## Later milestones

### 3 — Adaptive alert control and event grouping

Separate anomalous minute observations, market events and human-facing notifications. Measure both observation-level and event-level outcomes.

### 4 — Structured incident intelligence

Persist incident timelines, price/OHLC, base and quote volume, buy/sell volume, trade activity, feature values, detector metadata and session identity. Calculate 5m, 15m and 1h outcomes only after those horizons have elapsed; never leak them into historical detection decisions.

### 5 — Hybrid retrieval and RAG

Use PostgreSQL as the numerical source of truth. Combine structured filtering with semantic retrieval of incident summaries. Embeddings are not authoritative for numeric comparisons.

### 6 — Grounded LLM analyst

Generate investigation reports from stored evidence and retrieved incidents. Separate observed facts, historical comparisons and hypotheses. Do not allow the LLM to create or change anomaly scores.

### 7 — Live operations and release

Only after offline detection/replay behaviour is defensible, build the backend-owned monitoring lifecycle, enforce active-session alert boundaries, connect dashboard controls, add alert operations, deployment, monitoring and portfolio documentation.

## Working rules

- Use feature branches and pull requests for meaningful changes.
- Inspect related source and tests before changing interfaces.
- Make small, reviewable changes.
- Run targeted tests, then the full suite and Ruff.
- Do not run long-lived market workers unnecessarily; use offline replay first.
- Never claim a capability or benchmark result that has not been implemented and measured.
