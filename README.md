# PulseRisk 2.0 — Crypto Market Surveillance and Trend Intelligence

PulseRisk monitors BTC/USDT on Binance Spot and helps an analyst investigate unusual trading activity. It turns finalized one-minute candles into eight market signals, scores each observation with an online anomaly detector, and groups related alerts into incidents. The dashboard lets you trace an alert back to the underlying market records. A LangGraph assistant can explain the evidence and compare it with earlier incidents.

## Key features

- **Trend Intelligence** shows the current BTCUSDT regime, elapsed time, strength, five- and fifteen-minute continuation and ending probabilities, historical chart overlays and completed trends. Overview shows a compact summary.
- **Live Surveillance** lets you start and stop candle ingestion, feature processing, anomaly detection and the live price ticker together or independently.
- **Features** shows price moves, volatility and trading activity alongside threshold crossings. **Anomaly Monitor** aligns raw scores with candle closes so you can inspect high-scoring minutes.
- **Alert Center** lets you review, acknowledge and resolve alerts. Each alert stores the feature values and model information behind it.
- **Investigation** offers a brief explanation and a **Deep Investigate** view with observations, comparisons, hypotheses, limitations and sources. Both views use the same report for an unchanged question and incident.
- **AI Assistant** opens as a floating chat or a full workspace. Ask about a market event or the implementation, for example, “How does PulseRisk decide whether an alert is critical?”

## Architecture

```mermaid
flowchart TD
    B[Binance Spot] -->|Closed candles| I[Candle ingestion]
    B -->|Live price| T[Ticker cache]
    I --> DB[(PostgreSQL)]
    DB -->|Candles| F[Feature worker]
    F -->|Feature vectors| DB
    F --> R[Confirmed trend state]
    R --> H[Logistic hazards at 5 and 15 minutes]
    H -->|Versioned forecasts and delayed outcomes| DB
    R -->|Minute state and episodes| DB
    DB -->|Features| D[Online Isolation Forest]
    D --> C[Calibration and alerting]
    C -->|Scores, alerts and incidents| DB
    T --> API[FastAPI]
    DB <--> API
    API <-->|HTTP and streaming chat| UI[React dashboard]
    API <--> L[LangGraph]
    L <-->|Evidence and conversation state| DB
    L <--> O[Ollama embeddings]
    L <--> G[Groq]
```

The ticker updates the price display independently. Detection uses closed candles, so multiple price updates within a minute do not generate multiple model observations. The detection pipeline runs without an LLM.

## Technology stack

| Layer | Tools |
| --- | --- |
| Dashboard | React, Vite, Plotly |
| API and workers | Python, FastAPI, asyncio, WebSockets |
| Storage | PostgreSQL, SQLAlchemy, asyncpg, psycopg, Alembic |
| Detection | PySAD, NumPy |
| Investigation | LangGraph, Groq, Ollama, Pydantic |
| Quality and delivery | pytest, Node test runner, Ruff, ESLint, GitHub Actions, Docker Compose |

## Market Trend Intelligence

The [trend engine](src/pulserisk/trends/engine.py) reads finalized Binance BTCUSDT one-minute candles in timestamp order. The feature worker runs it in an independent transaction after processing new features and checks for missed closes every ten seconds. The four existing worker controls are unchanged. The trend path uses no anomaly score, language model or external prediction service.

### Direction, strength and time

At a candle close, divide the 30-minute log price change by the trailing 60 one-minute returns’ population standard deviation times √30. Floor the standard deviation at 10⁻¹⁰. Values at or above +1.25 propose uptrend, and values at or below −1.25 propose downtrend. Otherwise keep the current direction while its direction-adjusted score exceeds 0.35, or propose sideways. Three consecutive identical proposals confirm the new state. Start time is the confirmation close. Elapsed minutes count from zero. The dashboard shows strength along the current direction and compares it with the preceding minute in the same episode.

Ingestion can fill up to 480 prior closed minutes for startup. The initial scan considers at most 780 closed candles. The filter needs 61 consecutive candles for the first decision, 60 more decisions of context and a sideways observation before publishing a known state. Gaps reset continuity and leave unresolved outcomes unknown. Refreshing the browser does not reset the stored state. A close two minutes old is stale. Sideways, stale or warming data has no current directional forecast.

### Continuation and ending risk

Two standardized L2 logistic hazards (C = 0.5) estimate exit by minute five and exit in the following ten minutes conditional on surviving five. The inputs include the original eight features, direction, age, strength, aligned momentum, slope, moving-average separation, distance from the directional extreme, recent switches and the exit-zone flag. Continuation is 1 − hazard for five minutes and the product of both non-exit probabilities for fifteen minutes. Ending risk is the complement. A confirmed move into sideways ends a trend even if price never reverses.

The estimated median is within five minutes if the first continuation probability falls to 50% or less, between five and fifteen if the second crosses 50%, and beyond fifteen otherwise. There is no extrapolated reversal timestamp. Plot shading is aligned with candle closes. Missing minutes remain unshaded.

The [original trend study](docs/TREND_INTELLIGENCE_RESEARCH_REPORT.md) used 250,560 BTCUSDT candles, 2,506 directional episodes and 675 held-out episodes. Its expanding-window evaluation produced these pooled results on 19,832 active minutes in November and December 2026. Lower Brier is better.

| Horizon | Age-conditioned historical Brier | Logistic Brier | Relative reduction | Predicted / observed survival |
|---|---:|---:|---:|---:|
| 5 minutes | 0.13127 | 0.07091 | 46.0% | 83.60% / 83.05% |
| 15 minutes | 0.22655 | 0.14242 | 37.1% | 53.00% / 52.14% |

These results concern persistence of this rule on one market. Overlapping lookbacks create mechanical persistence. Repeated minutes from the same episode are dependent. Performance at episode entry differs from performance later in a trend. These figures do not establish profitability or predict return direction.

### Model artifact and training

The small [versioned JSON artifact](src/pulserisk/trends/btc_hazard.json) includes column order, training cutoff, sample counts, scaling parameters, coefficients and intercepts. It uses the July–November 2026 training window of the December fold. The worker loads and caches it on demand and excludes decisions at or before the training cutoff. A missing or invalid artifact leaves direction available without a probability. Check the packaged model from the repository root with the virtual environment active.

```bash
python -m pulserisk.trends.model
```

Training is optional. To rebuild using the cached pr07.csv through pr11.csv replays, run the following. The training script uses the original causal feature and event construction, excludes incomplete follow-up and trains only the two supported intervals. Restart the API after replacing a model. Set PULSERISK_TREND_MODEL to a different JSON path before starting the API to override the packaged file.

```bash
python -m pip install -e ".[api,training]"
python scripts/train_trend.py data/processed/trends
python -m pulserisk.trends.model
```

Replay CSVs are local and ignored by Git. To rebuild them on a new checkout, run this once before training. It verifies the original [archive hashes](research/hybrid_forecasting/archives.txt) and processes one month at a time. The original replay computes anomaly scores, which the trend trainer excludes.

```bash
set -e
dest=data/processed/trends
mkdir -p "$dest"
for m in 07 08 09 10 11; do
  file="BTCUSDT-1m-2026-$m.zip"
  curl -fsSL "https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1m/$file" -o "$dest/$file"
  hash=$(awk -v month="2026-$m" '$1==month {print $2}' research/hybrid_forecasting/archives.txt)
  printf '%s  %s\n' "$hash" "$dest/$file" | shasum -a 256 -c -
  python research/replay_month.py "$dest/$file" "$dest/pr$m.csv"
done
```

### Trend API and audit trail

| GET path under /api/markets/BTCUSDT/trends | Contents |
|---|---|
| /current | Availability, close time, regime, start, age, strength and supported forecast |
| /timeline?limit=180 | Confirmed minute states for chart overlays |
| /episodes?limit=5 | Most recently completed directional episodes |
| /predictions?limit=100 | Forecasts, model versions, creation times, outcomes and per-horizon Brier losses |

Use the oldest returned as_of timestamp as a timezone-aware before parameter for older predictions. The additive trend_minutes table keys each decision by symbol and UTC close. At each horizon a prediction succeeds if the exact same episode remains active. Returning to the same direction after an interruption counts as an ending. Pending or unobservable outcomes remain null. For forward accuracy, average non-null Brier losses by model version and horizon where replay is false. Historical startup decisions and late processing are marked separately.

Trend questions use local, read-only LangGraph tools even when baseline chat is enabled. Ask “What is the current BTCUSDT trend?”, “Is the current trend weakening?” or “Show the last five completed trends.” Answers use stored observations and withhold estimates when evidence is unavailable.

## How anomaly detection works

1. **Build a feature vector.** Each calculation needs 61 consecutive finalized candles. The eight inputs are one-minute log return, one-hour return, volatility over five minutes, fifteen minutes and one hour, relative volume, volume imbalance and trade-count ratio.
2. **Score the minute.** An [Online Isolation Forest](src/pulserisk/detection/online_iforest.py) learns from the stream without labeled examples. It uses 100 trees, a 2,048-observation window and a 60-observation warm-up. Unusual combinations of features are easier for the trees to isolate.
3. **Rank the raw score.** The [calibrator](src/pulserisk/detection/calibration.py) measures the fraction of scores in a rolling window of up to 1,000 that fall below the current score. It needs at least 200 prior scores before enabling alerts. Stored history can seed both warm-ups.
4. **Create an alert.** The [processor](src/pulserisk/detection/processor.py) saves the score and any qualifying alert together. Related alerts are grouped into incidents for investigation.

| Calibrated rank | [Severity](src/pulserisk/detection/severity.py) |
| --- | --- |
| Below 0.990 | No alert |
| 0.990 to below 0.995 | Medium |
| 0.995 to below 0.999 | High |
| 0.999 and above | Critical |

For example, volume at three times its baseline triggers the relative-volume indicator. If the combined observation ranks at 0.975, no alert is created. A rank of 0.997 creates a **High** alert once calibration is ready. The rank describes rarity relative to recent observations. It cannot tell you the probability of a crash or the direction of the next price move.

## How the assistant uses evidence

[LangGraph](src/pulserisk/assistant/graph.py) routes questions to market tools, project code, approved research or general conversation. Explicit requests can override a generic model route. The assistant uses retrieval-augmented generation (RAG) to supply relevant records and excerpts to the model.

- **Market questions** use read-only database queries. Incident investigations present numerical facts from PostgreSQL separately from generated explanations.
- **Historical comparisons** combine SQL filtering and embedding similarity through reciprocal rank fusion. Retrieval excludes the current incident and limits matches to earlier records.
- **Project questions** combine BM25 keyword matching with embedding similarity. Retrieved excerpts are checked against approved local files.
- **Citations** are checked against the supplied references before grounded assistant text is streamed. Reference checks cannot establish that every interpretation is correct.

If report generation or citation validation fails with HTTP 503 or 502, the dashboard tries to show database observations with a warning. The analyst can still inspect the evidence when those records are available.

## Run locally

Use Python 3.11–3.13, Node.js 22.12+ with npm, Git and Docker Compose v2. The commands below use a macOS or Linux shell. Live ingestion needs access to Binance Spot.

### 1. Install the backend

```bash
git clone https://github.com/sethu6332/PulseRisk.git
cd PulseRisk
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[api,dev]"
cp .env.example .env
```

Set a unique `POSTGRES_PASSWORD` in `.env` before starting PostgreSQL for the first time. Keep this file private. For AI explanations, add `GROQ_API_KEY` to the same file before starting the API. Questions and selected evidence can be sent to Groq.

### 2. Start PostgreSQL and FastAPI

```bash
docker compose up -d --wait db
python -m alembic upgrade head
python -m pulserisk.trends.model
python -m uvicorn pulserisk.api.main:app --host 127.0.0.1 --port 8000
```

Keep this terminal running. Check [API readiness](http://127.0.0.1:8000/api/health/ready) or open the [API documentation](http://127.0.0.1:8000/docs).

### 3. Start the dashboard

Open a second terminal at the repository root.

```bash
cd frontend
npm ci
npm run dev
```

Open [localhost:5173](http://localhost:5173), select **Live Surveillance → Start all**, and check the four worker states. Vite forwards `/api` requests to FastAPI. Monitoring starts manually. On a fresh database, allow time for candles, features and scores to accumulate. A live price can appear well before an alert.

Alternatively, once the API is running, use a third terminal to start all four workers and read the trend. Use either Start all or the POST command once per API session.

```bash
curl -fsS -X POST http://127.0.0.1:8000/api/system/start
curl -fsS http://127.0.0.1:8000/api/markets/BTCUSDT/trends/current
```

### 4. Enable retrieval and AI investigations (optional)

Install Ollama and start it with `ollama serve` if it is not already running. Open another terminal at the repository root.

```bash
source .venv/bin/activate
ollama pull nomic-embed-text
python scripts/index_project_code.py
python scripts/index_historical_knowledge.py
```

Rebuild the relevant index after code changes or when new incident summaries or approved documents are available. A fresh database has no prior incidents to compare. Restart the API after changing its environment settings.

## Tests, evaluation and limitations

At [commit `bafab20`](https://github.com/sethu6332/PulseRisk/commit/bafab203774397ccbcac5a1c3adbd500c66ab26a), **432 backend tests and 39 frontend tests** passed locally.

GitHub Actions separately reported successful runs for [Python CI](https://github.com/sethu6332/PulseRisk/actions/runs/49172959726), [Frontend CI](https://github.com/sethu6332/PulseRisk/actions/runs/49172959746) and the [production container build](https://github.com/sethu6332/PulseRisk/actions/runs/49172959744).

Some tests write data. From the repository root, use a new terminal and a separate database. With the local Compose service running, create the test database once.

```bash
docker compose exec -T db sh -c 'createdb -U "$POSTGRES_USER" pulserisk_test'
```

Run the checks in that terminal.

```bash
source .venv/bin/activate
export POSTGRES_DB=pulserisk_test
python -m alembic upgrade head
python -m alembic check
python -m pytest -q
ruff check .
python scripts/evaluate_pulserisk.py --output /tmp/pulserisk-evaluation.json
(cd frontend && npm test && npm run lint && npm run build)
```

The offline evaluation uses synthetic data and fixed examples. It checks pipeline behavior under known conditions. Real-world detection accuracy remains unmeasured.

| Offline evaluation | Result | What it establishes |
| --- | --- | --- |
| Synthetic replay | 320 observations, 82 scored, 0 alerts | Exercises warm-up and gap handling. This run cannot establish alert sensitivity. |
| Incident grouping and boundaries | Exact match on fixtures | The supplied examples grouped as expected. |
| Synthetic historical retrieval | Recall@5 of 1.00, MRR of 0.8333 | Measures ranking on synthetic examples only. |
| Assistant guard checks | 13 of 13 passed | Tests deterministic citation and abstention behavior. Live answer quality remains unmeasured. |

**Scope and limitations.** The dashboard focuses on BTC/USDT. The anomaly timeline loads up to 20,000 candles and 20,000 scores and ranks only matching observations. Real-market precision, recall and false-alert rates require independently labeled events. The approved research corpus is empty by default. Generated hypotheses need analyst review, and unusual activity alone cannot establish manipulation or causation.

## Future Enhancements

These ideas are proposed extensions beyond the current BTC/USDT surveillance pipeline.

- **Predictive anomaly forecasting** — Train supervised models on past returns, volatility, volume and anomaly scores to estimate the likelihood of an alert in a future time window.
- **Multi-asset surveillance** — Monitor additional trading pairs with separate baselines for each market.
- **Alternative anomaly detectors** — Compare autoencoders and other models with the Online Isolation Forest on the same chronological replay.
- **Market sentiment analysis** — Add time-stamped news and sentiment as context for investigations while keeping market observations separate.
- **Model drift monitoring** — Track shifts in feature distributions and alert frequency, then measure changes in detection quality as labeled incidents become available.

## Further reading

[Assistant design](docs/UNIFIED_ASSISTANT.md) · [Historical retrieval](docs/HISTORICAL_RETRIEVAL.md) · [Evaluation methodology](docs/EVALUATION_FRAMEWORK.md) · [Deployment guide](docs/PRODUCTION_DEPLOYMENT.md) · [Production limitations](docs/PRODUCTION_HARDENING.md)
