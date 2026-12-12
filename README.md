# PulseRisk

AI-Powered Real-Time Financial Market Intelligence Platform.

## Overview

PulseRisk is an end-to-end FinTech application designed to
monitor cryptocurrency markets, detect unusual market behaviour
using Machine Learning, and provide contextual analysis through
a Large Language Model.

## Core Capabilities

- Real-time cryptocurrency market data ingestion.
- Market feature engineering.
- Streaming anomaly detection.
- Historical market analysis.
- LLM-powered financial intelligence.
- Tool-calling AI analyst.
- Financial news retrieval.
- Interactive monitoring dashboard.

## Technology Stack

- Python
- WebSockets
- Pandas and NumPy
- PySAD and Scikit-learn
- PostgreSQL
- FastAPI
- GPT-OSS 20B via Groq
- Streamlit and Plotly
- Docker

## Development Status

Currently in development.

## Getting Started

Clone the repository and create a virtual environment.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

### Step 6 — Create our first test

```bash
cat > tests/test_package.py <<'EOF'
from pulserisk import __version__


def test_package_version():
    assert __version__ == "0.1.0"

## Evaluation and production hardening

Run the deterministic offline evaluation suite (synthetic fixtures only):

```bash
python scripts/validate_evaluation_datasets.py
python scripts/evaluate_pulserisk.py
python scripts/evaluate_project_rag.py
python scripts/evaluate_historical_detection.py --symbol BTCUSDT
pytest -q
ruff check .
```

The offline evaluation command does not require a database, Ollama or Groq.
The project-code RAG evaluation requires PostgreSQL, an indexed project-code
corpus and local Ollama. Historical detection replay requires persisted market
features in PostgreSQL. Reports are atomically written under
`evals/reports/` and are git-ignored. Synthetic fixtures are not production
accuracy labels; metrics without independently verified ground truth are
reported as `null` with status `not_evaluable`.

For production API deployments, configure a trusted reverse proxy and set
`PULSERISK_ENV=production`, `PULSERISK_AUTH_MODE=trusted_proxy`, and a
server-only `PULSERISK_TRUSTED_PROXY_SECRET`. The proxy must strip inbound
`X-PulseRisk-*` headers and inject authenticated identity and role headers.
See `docs/PRODUCTION_HARDENING.md` and `docs/EVALUATION_FRAMEWORK.md`.

Optional live Groq evaluation is available with
`PULSERISK_LIVE_LLM_EVAL=1`, `--confirm-live`, and a manually verified
dataset. It is deliberately excluded from CI and may incur provider charges.
See `evals/README.md` for the input schema and versioned pricing configuration.

Historical incident and approved research RAG evaluators are available with
`python scripts/evaluate_historical_rag.py` and
`python scripts/evaluate_research_rag.py`. These live corpus evaluators require
curated human-verified relevance labels before reporting quality metrics; the
checked-in templates remain empty and produce truthful not-evaluable reports.
