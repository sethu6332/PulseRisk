# Historical hybrid retrieval

PulseRisk keeps exact market facts in PostgreSQL. Historical retrieval never
embeds individual 1-minute candles or raw model scores; it embeds persisted
incident summaries and explicitly approved research text only.

## Approved research documents

Place reviewed Markdown or plain-text documents under:

`docs/research/approved/`

Only `.md` and `.txt` files beneath this directory are indexed. Drafts,
PDFs, other folders, hidden files, and symlinks are ignored. The indexed
document reference is repository-relative, for example
`docs/research/approved/microstructure.md`.

## Local embeddings and indexing

The default provider is a local Ollama instance. Install/pull an embedding
model once, then configure:

```bash
ollama pull nomic-embed-text
export PULSERISK_OLLAMA_BASE_URL=http://127.0.0.1:11434
export PULSERISK_EMBEDDING_MODEL=nomic-embed-text
python scripts/index_historical_knowledge.py
```

The indexing command upserts deterministic summaries for persisted incidents
and chunks approved research documents into PostgreSQL. Re-running it is
idempotent; changed incident summaries/documents are re-embedded, and removed
approved documents are removed from the semantic index. Unit tests inject
mock embedding providers and never call Ollama or another external API.

The semantic index stores embedding vectors as PostgreSQL JSONB alongside
source metadata. Similarity is computed over SQL-filtered incident chunks and
approved research chunks. It does not require the pgvector extension.

## Search API

`GET /api/markets/{symbol}/retrieval/search` accepts `query`, optional
`incident_id`, a paired `start_time`/`end_time`, severity,
calibrated-score bounds, peak-feature thresholds, and `limit`.

Example:

```text
/api/markets/BTCUSDT/retrieval/search?query=volume%20imbalance%20and%20order-flow&severity=critical&min_calibrated_score=0.98&min_relative_volume=2.5&limit=10
```

The service applies exact incident filters in SQL first, then performs semantic
ranking on the eligible incident summaries and approved research chunks. The
response combines SQL and semantic ranks using Reciprocal Rank Fusion and
includes incident/document references, source timestamps, similarity scores,
and original indexed record IDs. Research documents are contextual material,
not authoritative market-data records.
