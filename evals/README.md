# PulseRisk evaluation datasets

All datasets use JSON, carry a stable `dataset_id`, a `version`, and a
`data_origin`. Synthetic fixtures are explicitly labelled and must never be
presented as evidence of production accuracy.

## Dataset inventory

- `detection_synthetic_v1.json`: seed, symbol set, observation count, start
  time, gap injection and fixed regime definitions for deterministic feature
  generation.
- `calibration_synthetic_v1.json`: seeded raw-score generator definition.
- `incidents_synthetic_v1.json`: synthetic alert rows and expected incident
  memberships for testing the existing deterministic grouping implementation.
- `historical_retrieval_golden.json`: synthetic incident relevance references
  and synthetic ranking fixtures used to test Recall@5 and MRR calculations.
  It is not a production retrieval benchmark.
- `research_retrieval_golden.json`: current approved research corpus inventory.
  It intentionally contains no documents or relevance labels.
- `llm_safety_cases.json`: deterministic citation, abstention and prompt
  injection string fixtures.
- `project_rag_golden.json`: existing curated repository question set. It does
  not yet include manually verified line-range labels.

## Commands

From the repository root:

```bash
python scripts/evaluate_pulserisk.py
python scripts/evaluate_project_rag.py
pytest -q
ruff check .
```

The offline evaluation runner does not call Groq or Ollama and does not require
PostgreSQL. The project-code RAG evaluator requires a running PostgreSQL
database, an indexed project-code corpus, and the configured local Ollama
embedding model.

Reports are written atomically below `evals/reports/`, which is git-ignored.
Use `--output path/to/report.json` to select a deterministic output path.

## Metric definitions

- **Recall@5**: number of relevant references present in the first five ranked
  results divided by the number of labelled relevant references for a query.
  Per-query values are averaged over evaluable cases only.
- **MRR**: reciprocal rank of the first relevant retrieved reference, averaged
  over evaluable queries. A query with labels but no relevant result has MRR 0.
- **Citation precision**: unique cited references that exist in the retrieved
  source registry divided by all unique citations.
- **Citation validity**: whether every cited reference exists in the source
  registry.
- **Correct file/symbol identification**: Recall@5 and MRR over curated expected
  repository files and symbols.
- **Line-range accuracy**: requires manually verified expected line ranges.
  It remains not evaluable until those labels exist.
- **Incident event precision/recall**: require independently verified event
  labels and a documented matching horizon. Neither is inferred from the
  conformal anomaly score.

## Data provenance and limitations

Synthetic datasets are deterministic from their declared seed or explicit
fixture content. They exercise metric logic, chronological replay, gap policy
and expected incident grouping, not production detection quality.

Historical market precision, recall, false-positive rates and missed-event rates
are null/not-evaluable until manually verified labels and a matching horizon
exist. The approved research corpus is currently empty, so no research retrieval
quality score is published. Live LLM latency, tokens and cost are unavailable
unless an opt-in live run returns usage fields; cost additionally requires a
versioned pricing configuration. Provider credentials must never be included in
reports.

Reports record UTC generation time, evaluated Git commit SHA, dataset hashes,
configuration, sample counts, metric definitions/statuses, missing data,
limitations, errors and warnings.


## Optional live Groq evaluation

Live calls are disabled in ordinary CI. Prepare a separate JSON dataset whose
`data_origin` is `curated_human_verified`, with non-empty cases containing
`case_id`, `question`, `evidence_package`, and `source_refs`. Optional
`required_claims`, `forbidden_claims`, and `require_abstention` fields
provide deterministic text-level checks. Synthetic fixtures are rejected.

```bash
PULSERISK_LIVE_LLM_EVAL=1 python scripts/evaluate_llm_live.py \
  --confirm-live \
  --dataset path/to/curated_llm_cases.json
```

This sends real requests to Groq and may incur cost. Reports contain model,
latency and provider-reported token usage when supplied. Estimated cost is
left null unless an explicit versioned pricing JSON is passed with
`--pricing path/to/pricing.json`. The checked-in
`llm_live_cases.template.json` and `pricing.template.json` are empty
templates, not ground truth or price data.


## Independent historical and research RAG evaluators

The two live evaluators use the existing hybrid search service with an explicit
corpus selector. They require Ollama and PostgreSQL only when a non-empty
curated dataset is supplied:

```bash
python scripts/evaluate_historical_rag.py
python scripts/evaluate_research_rag.py
```

The checked-in curated templates intentionally contain no relevance labels.
Each live evaluator emits `null`/not-evaluable quality metrics without
connecting to Ollama or PostgreSQL until real, manually verified labels are
added. Historical cases use real persisted `incident:<integer-id>` references.
Research cases use approved document paths and exact
`document:<path>:<chunk-index>` section keys. The research evaluator first
checks the approved corpus inventory; an empty approved directory cannot
produce a retrieval-quality score.

Optional `cited_source_refs` fields in curated cases allow answer-level
citation precision and validity to be evaluated independently from retrieval.
