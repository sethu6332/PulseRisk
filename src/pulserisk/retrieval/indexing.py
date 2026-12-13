"""Index incident summaries and explicitly approved research documents."""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.config import PROJECT_ROOT
from pulserisk.retrieval.embeddings import EmbeddingProvider, validate_embedding
from pulserisk.retrieval.summaries import build_incident_summary
from pulserisk.storage.models import HistoricalKnowledgeChunk, MarketIncidentRecord


@dataclass(frozen=True)
class ApprovedResearchDocument:
    """A document read from the dedicated approved research directory."""

    document_path: str
    content: str
    source_timestamp: datetime


def chunk_text(
    content: str,
    *,
    chunk_words: int = 220,
    overlap_words: int = 30,
) -> list[str]:
    """Split text deterministically on word boundaries with limited overlap."""
    if chunk_words < 1 or overlap_words < 0 or overlap_words >= chunk_words:
        raise ValueError("Invalid chunk size or overlap.")
    words = content.split()
    if not words:
        return []

    chunks = []
    step = chunk_words - overlap_words
    for start in range(0, len(words), step):
        chunk = " ".join(words[start : start + chunk_words])
        if chunk:
            chunks.append(chunk)
        if start + chunk_words >= len(words):
            break
    return chunks


def discover_approved_research_documents(
    *,
    project_root: Path | None = None,
    max_bytes: int | None = None,
) -> list[ApprovedResearchDocument]:
    """Read only Markdown/text files below docs/research/approved.

    Symlinks and paths escaping the approved root are ignored.
    """
    root = (project_root or PROJECT_ROOT).resolve()
    approved_root = root / "docs" / "research" / "approved"
    if (
        approved_root.is_symlink()
        or not approved_root.exists()
        or not approved_root.is_dir()
    ):
        return []

    documents = []
    total_size = 0
    for path in sorted(approved_root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        if path.suffix.lower() not in {".md", ".txt"}:
            continue
        if any(part.startswith(".") for part in path.relative_to(approved_root).parts):
            continue
        resolved = path.resolve()
        try:
            relative_to_root = resolved.relative_to(root)
        except ValueError:
            continue

        if resolved != path:
            continue
        total_size += resolved.stat().st_size
        if max_bytes and total_size > max_bytes:
            raise ValueError("Approved research exceeds the local read budget.")
        content = resolved.read_text(encoding="utf-8").strip()
        if not content:
            continue
        source_timestamp = datetime.fromtimestamp(
            resolved.stat().st_mtime,
            tz=UTC,
        )
        documents.append(
            ApprovedResearchDocument(
                document_path=relative_to_root.as_posix(),
                content=content,
                source_timestamp=source_timestamp,
            )
        )
    return documents


def _content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


async def _upsert_chunk(
    session: AsyncSession,
    *,
    source_key: str,
    source_type: str,
    symbol: str | None,
    incident_id: int | None,
    document_path: str | None,
    source_timestamp: datetime,
    chunk_index: int,
    content: str,
    embedding: Sequence[float],
    embedding_model: str,
) -> bool:
    vector = validate_embedding(embedding)
    digest = _content_hash(content)
    existing = await session.scalar(
        select(HistoricalKnowledgeChunk).where(
            HistoricalKnowledgeChunk.source_key == source_key
        )
    )
    if (
        existing is not None
        and existing.content_hash == digest
        and existing.embedding_model == embedding_model
        and len(existing.embedding) == len(vector)
    ):
        existing.source_timestamp = source_timestamp
        return False

    if existing is None:
        existing = HistoricalKnowledgeChunk(
            source_key=source_key,
            source_type=source_type,
            symbol=symbol,
            incident_id=incident_id,
            document_path=document_path,
            source_timestamp=source_timestamp,
            chunk_index=chunk_index,
            content=content,
            content_hash=digest,
            embedding=vector,
            embedding_model=embedding_model,
        )
        session.add(existing)
    else:
        existing.source_type = source_type
        existing.symbol = symbol
        existing.incident_id = incident_id
        existing.document_path = document_path
        existing.source_timestamp = source_timestamp
        existing.chunk_index = chunk_index
        existing.content = content
        existing.content_hash = digest
        existing.embedding = vector
        existing.embedding_model = embedding_model
    return True


async def index_incident_summaries(
    session: AsyncSession,
    embedder: EmbeddingProvider,
    *,
    symbol: str | None = None,
    as_of: datetime | None = None,
) -> int:
    """Upsert deterministic incident summaries; return changed chunk count."""
    timestamp = as_of or datetime.now(UTC)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("Index timestamp must be timezone-aware.")

    statement = select(MarketIncidentRecord).order_by(
        MarketIncidentRecord.symbol.asc(),
        MarketIncidentRecord.start_time.asc(),
        MarketIncidentRecord.id.asc(),
    )
    if symbol:
        statement = statement.where(MarketIncidentRecord.symbol == symbol.upper())
    incidents = list((await session.scalars(statement)).all())

    pending: list[tuple[MarketIncidentRecord, str]] = []
    for incident in incidents:
        content = build_incident_summary(incident, as_of=timestamp)
        existing = await session.scalar(
            select(HistoricalKnowledgeChunk).where(
                HistoricalKnowledgeChunk.source_key == f"incident:{incident.id}"
            )
        )
        if (
            existing is None
            or existing.content_hash != _content_hash(content)
            or existing.embedding_model != embedder.model_name
        ):
            pending.append((incident, content))
        elif existing is not None:
            existing.source_timestamp = incident.end_time

    if not pending:
        return 0

    embeddings = await embedder.embed_texts([item[1] for item in pending])
    if len(embeddings) != len(pending):
        raise ValueError("Embedding provider returned an unexpected vector count.")

    changed = 0
    for (incident, content), vector in zip(pending, embeddings, strict=True):
        changed += int(
            await _upsert_chunk(
                session,
                source_key=f"incident:{incident.id}",
                source_type="incident",
                symbol=incident.symbol,
                incident_id=incident.id,
                document_path=None,
                source_timestamp=incident.end_time,
                chunk_index=0,
                content=content,
                embedding=vector,
                embedding_model=embedder.model_name,
            )
        )
    await session.flush()
    return changed


async def index_approved_research_documents(
    session: AsyncSession,
    embedder: EmbeddingProvider,
    *,
    project_root: Path | None = None,
    chunk_words: int = 220,
    overlap_words: int = 30,
) -> int:
    """Index only explicitly approved Markdown/text documents."""
    documents = discover_approved_research_documents(project_root=project_root)
    expected_paths = {item.document_path for item in documents}
    existing_rows = list(
        (
            await session.scalars(
                select(HistoricalKnowledgeChunk).where(
                    HistoricalKnowledgeChunk.source_type == "document"
                )
            )
        ).all()
    )
    changed = 0

    # Remove references to documents that are no longer present in the
    # explicitly approved directory.
    for row in existing_rows:
        if row.document_path not in expected_paths:
            await session.delete(row)
            changed += 1

    for document in documents:
        chunks = chunk_text(
            document.content,
            chunk_words=chunk_words,
            overlap_words=overlap_words,
        )
        current_rows = {
            row.chunk_index: row
            for row in existing_rows
            if row.document_path == document.document_path
        }
        pending = []
        for chunk_index, content in enumerate(chunks):
            existing = current_rows.get(chunk_index)
            if (
                existing is None
                or existing.content_hash != _content_hash(content)
                or existing.embedding_model != embedder.model_name
            ):
                pending.append((chunk_index, content))
            else:
                existing.source_timestamp = document.source_timestamp

        embeddings = (
            await embedder.embed_texts([item[1] for item in pending])
            if pending
            else []
        )
        if len(embeddings) != len(pending):
            raise ValueError("Embedding provider returned an unexpected vector count.")

        for (chunk_index, content), vector in zip(
            pending,
            embeddings,
            strict=True,
        ):
            changed += int(
                await _upsert_chunk(
                    session,
                    source_key=(
                        f"document:{document.document_path}:{chunk_index}"
                    ),
                    source_type="document",
                    symbol=None,
                    incident_id=None,
                    document_path=document.document_path,
                    source_timestamp=document.source_timestamp,
                    chunk_index=chunk_index,
                    content=content,
                    embedding=vector,
                    embedding_model=embedder.model_name,
                )
            )

        # Remove old trailing chunks if a document became shorter.
        for chunk_index, row in current_rows.items():
            if chunk_index >= len(chunks):
                await session.delete(row)
                changed += 1

    await session.flush()
    return changed


async def index_historical_knowledge(
    session: AsyncSession,
    embedder: EmbeddingProvider,
    *,
    symbol: str | None = None,
    project_root: Path | None = None,
) -> dict[str, int]:
    incidents = await index_incident_summaries(
        session,
        embedder,
        symbol=symbol,
    )
    documents = await index_approved_research_documents(
        session,
        embedder,
        project_root=project_root,
    )
    return {"incident_summaries": incidents, "research_chunks": documents}
