# Unified PulseRisk AI Assistant

## Existing intelligence services

The assistant composes the existing Groq incident investigation graph, hybrid
historical retrieval service and local Ollama embedding provider. It does not
replace anomaly detection or create a second incident investigation workflow.

## Project-code retrieval

Approved source files are indexed with:

    python scripts/index_project_code.py

The index accepts Python, JavaScript, JSX, Markdown, JSON, YAML and TOML.
Python code is split at top-level functions, classes and methods. JavaScript
and JSX are split by named functions, components and classes. Other supported
formats use bounded line chunks. Each chunk records a repository-relative path,
symbol, line range, current Git commit SHA and embedding model.

Indexing excludes environment files, secret/credential directories, Git
metadata, virtual environments, dependency trees, generated/build directories,
lockfiles, minified assets, source maps and files larger than one megabyte.
Keyword BM25 and Ollama semantic similarity are fused with reciprocal-rank
fusion. Re-running the command upserts modified content and removes stale
chunks.

## Unified assistant API

- POST /api/assistant/conversations creates a private conversation.
- GET /api/assistant/conversations lists the current browser session's chats.
- GET /api/assistant/conversations/{id}/messages returns its checkpointed history.
- POST /api/assistant/chat streams Server-Sent Events for one turn.

A random HttpOnly browser cookie is used to derive the stored conversation owner
hash. Conversation IDs are checked against that hash before history/checkpoint
access. LangGraph uses PostgreSQL checkpoints with one thread ID per conversation.
The checkpointer is configured with strict message deserialization. The model,
database session and providers are request-scoped dependencies, not checkpoint
state.

## Routing and permissions

The graph routes general questions to Groq, project questions to code RAG,
market questions to the fixed parameterized market tool allowlist, incident
questions to the existing incident investigation workflow, and research questions
to approved-document retrieval.

Market tools are read-only SQLAlchemy queries or the existing PostgreSQL
analytics service. There is no SQL-generation tool, arbitrary SQL execution,
shell execution or unrestricted filesystem tool.

Observed database/code facts and model-generated hypotheses are represented
separately. Evidence references are checked against the retrieved source
registry before responses are saved. Groq credentials are read only by the
backend from the repository-root .env; never place the key in a Vite variable.

## Running the tool-enabled assistant locally

Run these commands from the repository root after starting Docker Desktop.
The backend reads the root .env without overriding shell variables.
Keep POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD and GROQ_API_KEY on
the backend. POSTGRES_HOST and POSTGRES_PORT default to 127.0.0.1 and 5432.
GROQ_MODEL defaults to openai/gpt-oss-120b. A key being present does not
guarantee model access or available quota.

```sh
docker compose up -d db
source .venv/bin/activate
unset POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD POSTGRES_HOST POSTGRES_PORT
unset GROQ_API_KEY GROQ_MODEL
alembic upgrade head
uvicorn pulserisk.api.main:app --host 127.0.0.1 --port 8000
```

In another terminal from the repository root, run the following.

```sh
cd frontend
npm run dev -- --host localhost
```

Open http://localhost:5173 and check for TOOLS ENABLED. Use the same browser
host for every turn. Vite proxies /api requests and forwards the session cookie.
Live Surveillance controls all four workers, including the live price ticker.
They start stopped. Stop all clears the live quote and leaves the API available. Stored queries work with monitoring stopped. Every HTTP conversation uses the LangGraph pipeline. The retired baseline
environment flag cannot bypass it. Direct provider evaluation is isolated in
`pulserisk.evaluation.assistant_baseline` and has no HTTP route.

Operational queries use the serving process's controller, ticker cache and read-only
database queries. Feature health checks the latest 61 closed minutes and up to six
feature rows, ignoring pre-session rows for continuity. The 90-second limit on
minute observations and five-second ticker limit indicate freshness only. A healthy
result does not verify exchange availability beyond those observations. Each
follow-up re-reads evidence. The conversation retains the subject and selected
feature. The evidence panel identifies the query that produced the answer.
A database outage can prevent chat itself because ownership and memory require
PostgreSQL.

## Retrieval setup

Ollama supplies embeddings. The optional PULSERISK_OLLAMA_BASE_URL defaults
to http://127.0.0.1:11434 and PULSERISK_EMBEDDING_MODEL to nomic-embed-text.
Start the Ollama app or run `ollama serve` in another terminal. Install
the selected model once if it is missing. Only place reviewed Markdown or
plain text documents in docs/research/approved. Rebuild indexes after changing
the model or sources. Indexing writes derived chunks to PostgreSQL and can
remove stale chunks. Chat tools never rebuild the indexes.

```sh
source .venv/bin/activate
ollama list
python scripts/index_historical_knowledge.py
python scripts/index_project_code.py
```

Historical search uses historical_knowledge_chunks. Assistant research searches
document chunks independently from incident history. It checks the text
against the current approved files using the default 220-word chunks and
30-word overlap. Reindex standard chunks if custom chunking was previously used.
Up to eight positive-similarity matches from the newest 2,000 eligible chunks
can be shown. Approved document reads are limited to 8 MB in aggregate.
Similar wording alone cannot establish relevance or causality.

Project search combines the stored project_code_chunks ranking with local BM25.
It considers the most recent 3,000 project index rows and up to 2,500 discovered
files. Cached local chunks are keyed by path, size and modification time.
Indexed matches only boost matching local text. Citations identify working-tree
locations, which may change after editing. The assistant limits search to
approved source, tests, scripts, migrations, frontend, documentation and named
root files. Research files have their own approval path. Secret and instruction
filters are heuristic. Keep confidential content outside approved files.
Selected excerpts and conversational context are sent to Groq for synthesis.

## Tool contracts and evidence flow

The LangGraph route node requests a typed AssistantIntent from Groq.
Local rules validate references, normalize relative times, and construct up
to four read-only market calls plus project and research reads. Reads execute
serially on the request session. A single explicit incident investigation can
also invoke the existing investigation graph. The answer node validates a
buffered response before emitting SSE chunks. Direct reports do not require
a successful Groq generation. General explanations use model knowledge.

| Operation | Inputs and result |
| --- | --- |
| get_alerts | Symbol, optional alert_ids, severity set, status, window and limit. Explicit IDs retrieve the linked score and exact finalized 1m candle when present. |
| get_incidents | Symbol, severity set and start-time window. Returns persisted groups, peak feature snapshots, volumes and alert spans. |
| get_incident_detail | One positive incident_id scoped to the symbol. Includes the earliest 100 linked alerts. |
| compare_incidents | Two through ten distinct incident_ids. Returns matches and missing IDs. Pairwise differences are calculated for exactly two matches. |
| previous | Resolves an earlier matching alert or incident by timestamp, optionally filtered by severity. An alert can lead to its persisted incident_id. |
| get_overview | Uses the dashboard service and reports ticker or persisted price provenance. |
| get_candles, get_scores, get_features | Symbol and optional UTC window. Newest records first. Candles require a persisted interval and finalization. Scores are raw model output. |
| get_market_analytics | Binance spot window, default trailing 24 hours. Uses existing summary, peaks and incident outcomes plus window statistics. |
| project_sources, research_sources | Question text and server-selected approved roots. Return excerpts and source references or an availability note. |

Lists default to 20 and cap at 100. Explicit record lookups take precedence
over list filters. Relative and ISO date windows use UTC, inclusive start and
exclusive end, up to 90 days. Alert time means feature time. Incident span
means last minus first linked alert time. Missing market data is never filled
with synthetic records. Score summaries combine versions in the selected window.

Return is last close divided by first open minus one. Drawdown is the largest
decline from a running high to a close. Realized volatility is the square root
of summed squared close-to-close log returns without annualization. It requires
at least three positive contiguous finalized minute closes. Signed volume
imbalance is buy minus sell divided by buy plus sell. These quantities are
reported as percentages. Peak volume is divided by mean observed volume.
Minute statistics are skipped above 14,400 observations. Counts and boundary
times describe coverage. Alert frequency uses elapsed hours in the requested window.

The planner retains ordered IDs, linked incidents and the active symbol per
conversation. Ambiguous references request clarification. Tool mode retains
up to 40 messages in active state and passes up to six abbreviated prior messages
to synthesis. This does not delete older PostgreSQL checkpoints. Operators
must configure database retention separately. Routing has a ten-second budget,
each read fifteen seconds, incident synthesis twenty-five seconds and final
generation twenty-eight seconds. Existing provider retries remain bounded.
Failures are reported separately from empty reads. Citation membership and
numeric checks cannot prove qualitative entailment. Inspect evidence before
drawing conclusions. No anomaly establishes manipulation or predicts direction.

## Verifying grounded answers

Run the Python regression suite against a separate migrated test database as
described in the README. The assistant tests cover session isolation, missing
evidence, stale data, repeated turns, invalid values and unavailable storage.
They also exercise the old environment flag with both values.

With the API and dashboard running locally, `node scripts/check_assistant_ui.cjs`
uses Playwright and Chromium to create a new private conversation on localhost
port 5173. It checks the rendered replies, evidence references and persisted
turns. Install Playwright outside the application if it is unavailable and
set NODE_PATH to that installation's node_modules directory. The script does
not change worker state. It prints answers to the local terminal.

| Evidence reference suffix | Read performed |
| --- | --- |
| get_system_health | Worker states, ticker freshness and pipeline checks. A stopped-worker query reads just the controller. |
| get_pipeline_health | Ingestion, features, detector and forecasting. |
| get_ingestion_health | Worker state and newest eligible one-minute Binance Spot candle. |
| get_feature_health | Closed candles, recent feature rows, lag, value validation and worker state. |
| get_detector_health | Latest stored score and its feature timestamp. Alert questions also count the preceding 24 hours. |
| get_forecasting_health | Latest trend and direction records, readiness, replay flag and matching close. |
| get_direction | Probabilities at the requested future close. |
| get_candle_count | Count of finalized one-minute candles for the selected symbol and time window. |
| get_product_guide | Application definitions and the feature names used by the detector. |

A latest stored observation does not establish why the feed stopped, whether
the model is accurate or why an alert was absent. Feature rows are stored
together. Per-feature arrival times cannot be inferred from the row timestamp.
