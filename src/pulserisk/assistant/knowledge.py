"""Verify indexed excerpts against approved files before handing them to Groq."""

import asyncio
import re
from functools import lru_cache
from pathlib import Path

from pulserisk.config import PROJECT_ROOT
from pulserisk.retrieval.hybrid import hybrid_historical_search
from pulserisk.retrieval.indexing import (
    chunk_text,
    discover_approved_research_documents,
)
from pulserisk.retrieval.project_code import (
    bm25_scores,
    chunk_project_file,
    discover_project_files,
    search_project_code,
    split_oversized_chunks,
)

UNSAFE = re.compile(
    r"(?i)password|passwd|api[_ -]?key|access[_ -]?token|bearer\s+|secret|"
    r"private key|database_url|postgres(?:ql)?(?:\+\w+)?://|gsk_|sk-[\w-]{12,}|"
    r"[A-Za-z0-9+/=_-]{48,}|ignore (?:all |any )?(?:previous|prior|above)|"
    r"system prompt|developer message|\[\[|<\|(?:system|assistant)|"
    r"(?:reveal|exfiltrate|disclose) (?:the |your )?(?:instructions|credentials)"
)
ALLOWED = (
    "src/pulserisk/",
    "tests/",
    "frontend/src/",
    "frontend/tests/",
    "docs/",
    "scripts/",
    "alembic/versions/",
)
ROOT_FILES = {
    "README.md",
    "DEVELOPMENT_LOG.md",
    "NEXT_TASK.md",
    "PROJECT_CONTEXT.md",
    "pyproject.toml",
    "frontend/package.json",
    "frontend/vite.config.js",
}
LAYERS = (
    "ingestion/kline_service.py",
    "features/processor.py",
    "detection/processor.py",
    "detection/incidents.py",
    "storage/models.py",
    "monitoring.py",
    "api/main.py",
    "assistant/graph.py",
    "retrieval/hybrid.py",
    "frontend/src/App.jsx",
)


@lru_cache(maxsize=600)
def chunks(path, root, mtime, size):
    return split_oversized_chunks(chunk_project_file(path, root))


def local_sources(query, indexed, root=PROJECT_ROOT):
    root = Path(root).resolve()
    candidates = []
    for path in discover_project_files(root)[:2500]:
        name = path.relative_to(root).as_posix()
        if (name not in ROOT_FILES and not name.startswith(ALLOWED)) or name.startswith(
            "docs/research/"
        ):
            continue
        if (
            any(x.startswith(".") for x in path.relative_to(root).parts)
            or path.resolve() != path
        ):
            continue
        try:
            stat = path.stat()
            for item in chunks(path, root, stat.st_mtime_ns, stat.st_size):
                if not UNSAFE.search(item.content + name + item.symbol):
                    candidates.append(item)
        except (SyntaxError, UnicodeError, OSError):
            continue
    terms = " ".join(
        t
        for t in re.findall(r"\w+", query.lower())
        if t not in "the how what where why for of and to is a does are".split()
    )
    docs = [
        f"{c.file_path} {c.symbol} {c.content}".replace("_", " ") + " " + c.symbol
        for c in candidates
    ]
    scores = bm25_scores(terms.replace("_", " "), docs)
    ranks = {
        (r["file_path"], r["symbol"], r["excerpt"]): 1 / (i + 1)
        for i, r in enumerate(indexed)
    }

    def score(i):
        c = candidates[i]
        return scores[i] + 12 * ranks.get((c.file_path, c.symbol, c.content), 0)

    order = sorted(range(len(scores)), key=score, reverse=True)
    picks = []
    if re.search(
        r"architecture|end.to.end|data flow|system design|how .*pulserisk works?",
        query,
        re.I,
    ):
        for layer in LAYERS:
            # Prefer orchestration and persistence definitions over DTOs.
            preferred = (
                "BinanceKlineIngestor",
                "MarketFeatureProcessor",
                "MarketAnomalyProcessor",
                "group_alerts_into_incidents",
                "MarketIncidentRecord",
                "MonitoringLifecycleController",
                "lifespan",
                "build_assistant_graph",
                "hybrid_historical_search",
                "App",
            )
            selected = next(
                (
                    i
                    for i in sorted(
                        order,
                        key=lambda i: (
                            candidates[i].symbol.split("#")[0] not in preferred
                        ),
                    )
                    if candidates[i].file_path.endswith(layer)
                    and len(candidates[i].content) > 120
                ),
                None,
            )
            if selected is not None:
                picks.append(selected)
    for i in order:
        if len(picks) >= 10 or score(i) <= 0:
            break
        if i not in picks:
            picks.append(i)
    sources = []
    for i in picks:
        c = candidates[i]
        location = f"{c.file_path}:{c.start_line}-{c.end_line}"
        sources.append(
            dict(
                source_ref=f"code:{location}:{len(sources)}",
                source_type="project_code",
                label=f"{location} {c.symbol}",
                file_path=c.file_path,
                symbol=c.symbol,
                start_line=c.start_line,
                end_line=c.end_line,
                excerpt=c.content[:1100],
            )
        )
    return sources


async def project_sources(session, provider, query):
    try:
        async with asyncio.timeout(4):
            indexed = await search_project_code(
                session, provider, query=query, limit=12
            )
    except Exception:
        if hasattr(session, "rollback"):
            await session.rollback()
        indexed = []
    sources = await asyncio.to_thread(local_sources, query, indexed)
    note = (
        ""
        if indexed
        else "Semantic project search unavailable or empty. Used local keyword search."
    )
    return sources, note


async def research_sources(session, provider, query, symbol):
    documents = await asyncio.to_thread(
        discover_approved_research_documents, max_bytes=8_000_000
    )
    if not documents:
        return (
            [],
            "No documents are present in docs/research/approved. "
            "Research is unavailable.",
        )
    approved = {d.document_path: set(chunk_text(d.content)) for d in documents}
    response = await hybrid_historical_search(
        session,
        provider,
        symbol=symbol,
        query=query,
        source_types=("document",),
        max_chunks=2000,
        limit=8,
    )
    sources = []
    for item in response.results:
        path = item.document_path
        if (
            item.source_type != "document"
            or item.content not in approved.get(path, ())
            or UNSAFE.search(item.content + path)
            or not item.similarity_score
            or item.similarity_score <= 0
        ):
            continue
        sources.append(
            dict(
                source_ref=f"document:{path}#chunk:{item.source_record_id}",
                source_type="research_document",
                label=path,
                file_path=path,
                excerpt=item.content[:1500],
                similarity_score=item.similarity_score,
            )
        )
    return (
        sources,
        ""
        if sources
        else "No matching approved chunks. Check the research index and "
        "embedding model.",
    )
