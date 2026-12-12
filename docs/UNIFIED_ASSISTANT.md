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
