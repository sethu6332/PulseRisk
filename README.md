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
