# PulseRisk 2.1 — Crypto Market Surveillance and Trend Intelligence

PulseRisk monitors BTC/USDT on Binance Spot and helps an analyst investigate unusual trading activity. It turns finalized one-minute candles into eight market signals, scores each observation with an online anomaly detector, and groups related alerts into incidents. The dashboard lets you trace an alert back to the underlying market records. A LangGraph assistant can explain the evidence and compare it with earlier incidents.

## Key features

- **Market Direction Forecast** shows the probabilities of uptrend, downtrend and sideways at two future closes, together with settled outcomes and recent accuracy.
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
    R --> M[Multiclass direction at 5 and 15 minutes]
    M -->|State probabilities and verified outcomes| DB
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

## Market Direction Forecast

On **Trend Intelligence**, the continuation cards answer whether the current directional episode survives without interruption. The direction table asks which state will be active at the exact close five or fifteen minutes ahead. It works during sideways periods too. A trend can end and restart before a target close, so the two estimates need not agree. The classes refer to the PulseRisk state rule, not the sign of a future price return.

Each eligible close gets two independently trained, temperature-calibrated **multinomial logistic regressions**. The worker caches the [versioned JSON](src/pulserisk/trends/direction.json) with column order, standardization, weights, intercepts, calibration temperatures and a cutoff. Training and XGBoost are offline only. Runtime scoring uses NumPy. The original hazard model and anomaly detector stay separate.

- **Inputs.** The eight PulseRisk features include imbalance and relative volume. The [shared transform](src/pulserisk/trends/direction.py) adds five- and fifteen-minute log returns and normalized momentum, EMA slopes and distances (spans 8 and 21 seeded from the first of 31 log closes), simple 14-return RSI, five-minute change in relative volume, state indicators, elapsed minutes, strength, threshold margins, recent switches and confirmation progress.
- **Storage.** PostgreSQL `direction_forecasts` stores UTC decision time, insertion time, replay flag, source state, version and two probability vectors ordered down, sideways, up. A later finalized state fills each outcome at its exact timestamp. Missing windows remain unscored. Backfill is flagged separately. A database savepoint isolates failures from trend survival. Startup can replay up to 720 recent decisions. The dashboard suppresses stale or unconfirmed forecasts and rounds each column to 100% using largest remainders.
- **Evidence.** [Direction API](http://127.0.0.1:8000/api/markets/BTCUSDT/trends/direction?limit=18) returns the latest forecast, historical calls with actual outcomes, and separate live and replay summaries. For each horizon, the dashboard summarizes up to 100 settled live calls for the latest model version. When none are available it shows labeled replay results instead. A change counts as correct only if the predicted class is the actual new class. The assistant answers “What is the probability of an uptrend in 15 minutes?” and “How accurate have recent direction forecasts been?” from stored evidence. Assistant accuracy excludes replays.

### Historical evaluation

The six existing monthly replays cover July 1 through December 21, 2026 UTC. From 250,560 finalized BTCUSDT minutes, the original replay warmups and the state initialization left 236,352 decision origins. Current states numbered 36,330 down, 164,433 sideways and 35,589 up. Shifts run independently inside consecutive segments. Removing incomplete windows left 236,322 five-minute and 236,262 fifteen-minute labels. Rows are overlapping minutes, not independent trials.

| Horizon | Downtrend (0) | Sideways (1) | Uptrend (2) |
|---|---:|---:|---:|
| 5 min | 36,330 | 164,403 | 35,589 |
| 15 min | 36,330 | 164,352 | 35,580 |

Fit on expanding prior months, purge origins whose label reaches the calibration period, and reserve the last seven calendar days before each evaluation month for temperature scaling. September, October and November selected each model by mean log loss. A learned winner also had to beat state-and-age transition frequencies on both loss measures in each validation month, with positive lower bounds from 3,000 paired UTC-day bootstrap draws. Transition probabilities use add-one smoothing within current state and age bins. Persistence repeats the current class with unit probability. The last calibration target closed at 00:00 UTC on December 1, the close of the last November candle. All December test origins came after that cutoff and were excluded from fitting, selection and calibration. December had been examined for earlier survival and volatility tasks.

December test results cover 27,867 and 27,857 origins respectively. Lower natural-log loss, summed three-class Brier loss and ten-bin confidence calibration error (ECE) are better. Persistence log loss floors zero probabilities at 1e−15.

| Minutes | Model | Log loss | Brier | Macro F1 | Balanced accuracy | ECE | Accuracy | Correct when changed |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 5 | Persistence | 3.2101 | .1859 | .8684 | .8684 | .0929 | 90.71% | 0% |
| 5 | State + age | .3199 | .1595 | .8687 | .8684 | .0129 | 90.73% | 0.31% |
| 5 | **Logistic** | **.1745** | **.1014** | .9017 | .8926 | .0032 | **93.16%** | 49.46% |
| 5 | XGBoost | .1777 | .1022 | .9014 | .8971 | .0035 | 93.09% | 47.84% |
| 15 | Persistence | 8.9493 | .5182 | .6294 | .6294 | .2591 | 74.09% | 0% |
| 15 | State + age | .6223 | .3499 | .5925 | .5424 | .0159 | 77.35% | 34.68% |
| 15 | **Logistic** | **.4493** | **.2623** | .7115 | .6618 | .0024 | **82.31%** | 53.16% |
| 15 | XGBoost | .4536 | .2658 | .7122 | .6677 | .0070 | 82.03% | 49.46% |

Absolute log-loss reductions against state + age were .1454 (95% day-bootstrap interval .1334–.1580) and .1730 (.1574–.1897). Logistic had the best probability losses, although XGBoost had slightly higher balanced accuracy. Logistic accuracy by current state (down, sideways, up) was 89.82%, 94.77%, 88.27% at five minutes and 78.04%, 84.16%, 77.27% at fifteen minutes.

**Limitations.** Sideways states dominate and the rolling regime rule creates mechanical persistence. A change here means a different endpoint, regardless of intervening switches. On 2,590 changed five-minute outcomes and 7,218 changed fifteen-minute outcomes, the models identified about half the new states. Direct up-to-down or down-to-up transitions were especially difficult. The logistic top class got 0 of 6 and 10 of 134 respectively. This is evidence for short-horizon state probabilities on one market, not a reliable reversal timer or trading signal. Bootstrap intervals are pointwise and do not capture multi-day dependence or model-fitting uncertainty.

See [full metrics and confusion matrices](research/direction/metrics.csv), [chronological splits](research/direction/splits.csv) and [historical examples](research/direction/examples.csv). Matrices use actual classes on rows and predicted classes on columns in 0, 1, 2 order.

### Reproducing the direction artifacts (optional)

Normal startup loads the bundled artifact automatically. The trainer expects pr07.csv through pr12.csv in data/processed/trends. Cached inputs are ignored by Git. To regenerate all six files on a clean machine, use the existing archive downloader and run the replay sequentially in the project virtual environment.

```bash
set -e
dest=data/processed/trends
mkdir -p "$dest"
python research/hybrid_forecasting/download.py "$dest" --all > "$dest/digests"
diff <(sort research/hybrid_forecasting/archives.txt) <(sort "$dest/digests")
for m in 07 08 09 10 11 12; do
  src="$dest/pr$m.zip"
  if [ "$m" = 12 ]; then src="$dest/dec.csv"; fi
  python research/replay_month.py "$src" "$dest/pr$m.csv"
done
```

To train with the cached files, install the optional dependencies. On macOS, XGBoost needs libomp. If necessary, set DYLD_LIBRARY_PATH to the scikit-learn wheel's .dylibs directory containing libomp.dylib. Restart FastAPI after replacing the artifact.

```bash
python -m pip install -e ".[api,dev,training,direction]"
python research/direction/train.py data/processed/trends
python -m pytest -q research/direction/test_alignment.py
```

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
| /direction?limit=18 | Endpoint probabilities, settled history and separate live and replay accuracy summaries |
| /current | Availability, close time, regime, start, age, strength and supported forecast |
| /timeline?limit=180 | Confirmed minute states for chart overlays |
| /episodes?limit=5 | Most recently completed directional episodes |
| /predictions?limit=100 | Forecasts, model versions, creation times, outcomes and per-horizon Brier losses |

Use the oldest returned as_of timestamp as a timezone-aware before parameter for older predictions. The additive trend_minutes table keys each decision by symbol and UTC close. At each horizon a prediction succeeds if the exact same episode remains active. Returning to the same direction after an interruption counts as an ending. Pending or unobservable outcomes remain null. For forward accuracy, average non-null Brier losses by model version and horizon where replay is false. Historical startup decisions and late processing are marked separately.

Trend questions use local, read-only LangGraph tools. Ask “What is the current BTCUSDT trend?”, “Is the current trend weakening?” or “Show the last five completed trends.” Answers use stored observations and withhold estimates when evidence is unavailable.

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

- **Worker checks** use the monitoring controller in the serving API process, finalized candles, stored feature and anomaly timestamps, and the ticker cache. Ask “Is kline ingestion working?”, “Why are my eight features stuck?” or “Check again.” All dashboard conversations use LangGraph. Direct provider chat is isolated to evaluation. A running worker can have stale output. The assistant flags unconfirmed output after 90 seconds for minute data and uses the ticker's five-second freshness window. It compares feature values only across consecutive minutes of the same version.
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

#### Check the dashboard connection

Run these checks through Vite so they test the same connection as the browser. Use the dashboard port printed by Vite if it differs.

```bash
curl -fsS http://localhost:5173/api/health/ready
curl -fsS http://localhost:5173/api/system/status
curl -fsS 'http://localhost:5173/api/markets/BTCUSDT/features?window=24h&limit=2'
```

If the API is ready but Vite returns 502, check that both processes use the same backend port. A mismatch can make Features, assistant memory and chat fail together. For example, if port 8000 is occupied, use these commands in the two terminals in place of the startup commands above.

```bash
# Backend terminal at the repository root with the virtual environment active
python -m uvicorn pulserisk.api.main:app --host 127.0.0.1 --port 8001

# Dashboard terminal inside frontend/
PULSERISK_DEV_API_URL=http://127.0.0.1:8001 npm run dev
```

To keep this setting across restarts, set `PULSERISK_DEV_API_URL=http://127.0.0.1:8001` in `frontend/.env.development.local` and restart Vite. Use the same port for direct API calls. Reload the dashboard and open **AI Assistant → New Chat** to establish a private browser session. A request to list conversations without a session cookie can return 401.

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

For historical reference, at [commit `bafab20`](https://github.com/sethu6332/PulseRisk/commit/bafab203774397ccbcac5a1c3adbd500c66ab26a), **432 backend tests and 39 frontend tests** passed locally.

For that earlier revision, GitHub Actions separately reported successful runs for [Python CI](https://github.com/sethu6332/PulseRisk/actions/runs/49172959726), [Frontend CI](https://github.com/sethu6332/PulseRisk/actions/runs/49172959746) and the [production container build](https://github.com/sethu6332/PulseRisk/actions/runs/49172959744).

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
