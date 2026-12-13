# PulseRisk

**AI-powered cryptocurrency market surveillance and investigation.**

PulseRisk ingests Binance market data, derives market features, scores unusual observations, persists alerts and incidents, and provides an evidence-oriented AI assistant for project and market investigation.

The current product is a **React + Vite frontend**, **FastAPI backend**, and **PostgreSQL** persistence layer.

## Product architecture

~~~mermaid
flowchart TB
    B[Browser] --> EDGE[Trusted TLS / Authentication Proxy]
    EDGE --> FE[React + Vite static app / Nginx]
    FE -->|REST and SSE| API[FastAPI application]
    API --> PG[(PostgreSQL)]
    API --> BINANCE[Binance REST / WebSocket]
    API --> GROQ[Groq chat completions]
    API --> OLLAMA[Ollama embeddings]
    API --> DET[Feature pipeline + online anomaly detector]
    DET --> PG
    API --> INT[Alerts, incidents, investigation and hybrid retrieval]
    INT --> PG
    MIG[Alembic migration job] --> PG
~~~

### Main components

| Layer | Responsibility |
| --- | --- |
| React + Vite | Market overview, live surveillance, features, anomaly monitor, alert center, investigation and AI Assistant |
| FastAPI | REST APIs, assistant streaming, market analytics, monitoring lifecycle, investigation orchestration and health checks |
| PostgreSQL | Candles, raw trades, market features, scores, alerts, incidents, retrieval records and assistant conversations/checkpoints |
| Detection | Feature processing, online anomaly scoring, calibration and alert generation |
| Retrieval | Project-code RAG and hybrid historical incident / approved-document retrieval |
| LLM integration | Groq-backed intent routing and investigation, Ollama-backed local embeddings |
| Operations | Alembic, Docker, Nginx, JSON logs, health probes, optional privacy-restricted Sentry error reporting and backup/restore scripts |

Market alerts are investigation signals, not proof of causation or a prediction of future price movement.

## Interface screenshots

Authentic Dashboard and AI Assistant screenshots still need to be captured from a running, authenticated deployment. No mock screenshots are included. Follow [the screenshot capture checklist](docs/screenshots/README.md) and add dashboard.png and assistant.png under docs/screenshots before the portfolio release.

## Technology

- **Frontend:** React, Vite, JavaScript and Plotly.
- **Backend:** Python, FastAPI, SQLAlchemy async, Pydantic and LangGraph.
- **Database:** PostgreSQL and Alembic.
- **Market data:** Binance REST and WebSocket feeds.
- **Detection and analytics:** online anomaly detection, feature engineering, calibration, historical market analytics and incident lifecycle.
- **AI and retrieval:** Groq API, Ollama embeddings, project-code RAG and hybrid retrieval.
- **Operations:** Docker, Docker Compose, Nginx, GitHub Actions, pytest and Ruff.

## Local development

### Prerequisites

- Python 3.11–3.13.
- Node.js 22 recommended for the Vite toolchain.
- Docker Engine and Docker Compose plugin.
- A Groq API key for LLM-backed features.
- Ollama with the configured embedding model for retrieval features.

### 1. Configure the environment

~~~bash
git clone https://github.com/sethu6332/PulseRisk.git
cd PulseRisk
cp .env.example .env
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[api,dev]"
~~~

Edit .env and replace the local database password placeholder with a unique password. Add your own Groq key only when using LLM features. Keep .env untracked. Local development can use POSTGRES_PASSWORD and GROQ_API_KEY environment values; production uses mounted *_FILE secrets.

### 2. Start PostgreSQL and apply migrations

~~~bash
docker compose up -d db
python -m alembic upgrade head
~~~

The root docker-compose.yml starts the local PostgreSQL service only.

### 3. Start the API

~~~bash
source .venv/bin/activate
uvicorn pulserisk.api.main:app --reload --host 127.0.0.1 --port 8000
~~~

Verify process liveness and database readiness:

~~~bash
curl -fsS http://127.0.0.1:8000/api/health/live
curl -fsS http://127.0.0.1:8000/api/health/ready
~~~

### 4. Start the frontend

In another terminal:

~~~bash
cd frontend
npm ci
npm run dev
~~~

Vite proxies /api requests to FastAPI during local development. Production builds use same-origin /api paths by default and do not fall back to localhost. Set VITE_API_BASE_URL only when intentionally deploying the frontend and API on different origins. VITE_* configuration is public and must never contain a secret.

## Testing and quality checks

Backend:

~~~bash
pytest -q
ruff check .
python scripts/validate_evaluation_datasets.py
python scripts/evaluate_pulserisk.py
~~~

Frontend:

~~~bash
cd frontend
npm ci
npm run test -- --run
npm run lint
npm run build
~~~

PostgreSQL migration validation:

~~~bash
python -m alembic upgrade head
python -m alembic check
~~~

## Production deployment

A non-root FastAPI image, React/Nginx production image, PostgreSQL-backed Compose stack, migration job, file-based secret support, database TLS configuration, health checks, and backup/restore scripts are included.

Start with [the production deployment guide](docs/PRODUCTION_DEPLOYMENT.md). The deployment requires an operator-supplied trusted authentication proxy, TLS termination, secret files, reachable Groq/Ollama services, and a verified backup/restore process. The application is not self-authenticating; the assistant's opaque session cookie is not user authentication. Do not publish the API port or bypass the trusted proxy.

## Evaluation results and limitations

The latest CI run on this deployment branch completed with **374 backend tests passed** and **14/14 frontend tests passed**. Ruff passed; PostgreSQL migrations applied and Alembic reported no pending metadata operations; the production Compose smoke test and both production image builds passed. The production smoke test exercised PostgreSQL, FastAPI readiness/liveness, the React/Nginx frontend and a trusted-proxy-authenticated monitoring-status route.

The deterministic evaluation run on the same CI revision reported:

| Diagnostic | Result | Interpretation |
| --- | ---: | --- |
| Synthetic detection observations | 320 | Fixed synthetic replay dataset |
| Observations scored after warmup/gap handling | 82 | Synthetic replay coverage only |
| Synthetic alerts emitted | 0 | The fixture run did not trigger an alert; it does not demonstrate detector sensitivity |
| Synthetic calibration scenarios | 8 | Deterministic calibration fixtures |
| Synthetic incident grouping | Exact fixture match | Deterministic fixture correctness, not real incident accuracy |
| Synthetic incident boundaries | Exact fixture match | Deterministic fixture correctness, not real boundary accuracy |
| Synthetic historical retrieval Recall@5 | 1.00 | Metric-pipeline diagnostic, not real retrieval quality |
| Synthetic historical retrieval MRR | 0.8333 | Metric-pipeline diagnostic, not real retrieval quality |
| Deterministic LLM safety fixture pass rate | 1.00 | Fixture pass rate, not live model quality |

**Not measured:** real-market precision/recall, false-positive and missed-event rates, production incident-retrieval relevance, approved-research retrieval accuracy (the approved research corpus is empty), project-code line-range accuracy, final answer-level citation accuracy, and live Groq quality/latency/cost. These require independently verified event labels, curated relevance labels, real approved documents or an explicitly enabled live evaluation. Unavailable metrics remain null / not evaluable rather than being presented as zero.

Synthetic fixture scores must not be presented as production anomaly accuracy.

## Deployment limitations and release gates

- Trusted-proxy authentication requires a correctly configured identity provider / reverse proxy that strips and re-injects identity headers.
- The API rate limiter and assistant conversation locks are process-local; the initial configuration uses one Uvicorn worker. Horizontal scaling requires distributed locking and shared rate limiting.
- Ollama availability and model installation are external operational dependencies.
- TLS certificates, cloud hosting, secret rotation, off-host backup retention, alerting integration and restore drills must be configured by the operator.
- Dashboard and Assistant screenshots remain a real-capture task for the portfolio owner.
- The deployment files are a production-oriented baseline, not a claim of production readiness. Perform environment-specific security, integration, load and disaster-recovery validation before launch.

## Documentation

- [Production deployment](docs/PRODUCTION_DEPLOYMENT.md)
- [Production hardening and security boundaries](docs/PRODUCTION_HARDENING.md)
- [Evaluation framework](docs/EVALUATION_FRAMEWORK.md)
- [Historical retrieval](docs/HISTORICAL_RETRIEVAL.md)
- [Unified AI Assistant](docs/UNIFIED_ASSISTANT.md)
- [Evaluation datasets and commands](evals/README.md)
- [Screenshot capture checklist](docs/screenshots/README.md)

## Project links

- Repository: https://github.com/sethu6332/PulseRisk
- Evaluation / hardening PR: https://github.com/sethu6332/PulseRisk/pull/7
