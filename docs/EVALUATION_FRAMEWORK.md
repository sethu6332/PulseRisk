# PulseRisk evaluation framework

## Architecture

The standard library-backed evaluation package is under
`src/pulserisk/evaluation/`:

- `detection.py`: chronological per-symbol prequential replay, raw-score
  distributions, fixed regime breakdown, warmup coverage and missing-minute
  diagnostics. A gap resets that symbol's detector and calibrator; candles are
  never interpolated.
- `calibration.py`: replays raw scores through the existing
  `OnlineScoreCalibrator` over configurable windows, readiness requirements
  and threshold sensitivities. Conformal scores are not interpreted as event
  probabilities.
- `incidents.py`: deterministic episode grouping fixtures and integrity checks
  for incident/alert/score references, symbol/time consistency and evidence
  timestamps.
- `retrieval.py`: Recall@5, MRR, correct source identification and citation
  validity/precision helpers for independent corpora.
- `llm.py`: deterministic response-grounding, citation, abstention and narrow
  prompt-injection string checks. These checks are not an LLM judge.
- `reliability.py`: failure classification and finite retry policy helpers.
- `security.py`: trusted-proxy auth policy, tool allowlist checks and
  secret-indicator scanning.
- `reporting.py`: schema-versioned report construction, dataset SHA-256
  provenance and atomic JSON persistence.

The production detector, calibrator, incident grouping, hybrid retrieval and
assistant graph remain the source implementations. Evaluation code imports and
exercises these implementations; it does not replace them.

## Reproducible commands

```bash
python scripts/evaluate_pulserisk.py
python scripts/evaluate_project_rag.py
pytest -q
ruff check .
```

The offline runner uses only versioned synthetic fixtures, deterministic
seeds, and the existing local detector/calibrator implementations. It does not
call Groq or Ollama and does not require a running database. The project-code
RAG evaluator is a separate live integration evaluation requiring PostgreSQL,
an indexed project code corpus and local Ollama.

Reports are atomically written to `evals/reports/` and include schema version,
run ID, UTC timestamp, evaluated Git SHA, dataset identifiers/hashes,
configuration, model/feature metadata, sample counts, metric definitions and
statuses, missing-data declarations, limitations, errors and warnings.

## Metric truthfulness

Unavailable values are JSON `null` and carry status `not_evaluable` plus an
explanation. The offline fixture run reports only synthetic diagnostics.
Historical incident precision/recall, false-positive and missed-event rates
require independently verified labels and a documented matching horizon.
The research corpus currently has no approved documents, so research Recall@5
is not evaluable. Project-code line-range accuracy requires manual line-range
labels. Live LLM quality, latency and token usage remain not evaluable without
opt-in live provider responses and appropriate reference labels.

No LLM-as-judge is treated as ground truth. Provider credentials are never
included in report data.
