"""SQL-filtered plus semantic historical retrieval with reciprocal-rank fusion."""

import math
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Float, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.retrieval.embeddings import (
    EmbeddingProvider,
    validate_embedding,
)
from pulserisk.retrieval.schemas import (
    HybridRetrievalResponse,
    RetrievedHistoricalContext,
)
from pulserisk.retrieval.summaries import build_incident_summary
from pulserisk.storage.models import (
    HistoricalKnowledgeChunk,
    MarketIncidentRecord,
)

RRF_K = 60
MAX_STRUCTURED_CANDIDATES = 1000


def cosine_similarity(
    left: list[float],
    right: list[float],
) -> float:
    """Calculate vector similarity; used only for semantic ranking."""
    if len(left) != len(right):
        raise ValueError("Embedding dimensions do not match.")
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True)) / (
        left_norm * right_norm
    )


def _validate_filters(
    *,
    start_time: datetime | None,
    end_time: datetime | None,
    min_calibrated_score: float | None,
    max_calibrated_score: float | None,
    end_before: datetime | None,
    feature_thresholds: dict[str, float | None],
    limit: int,
) -> None:
    if (start_time is None) != (end_time is None):
        raise ValueError("start_time and end_time must be supplied together.")
    if start_time is not None and end_time is not None:
        for name, value in (("start_time", start_time), ("end_time", end_time)):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must include a timezone.")
        if start_time >= end_time:
            raise ValueError("start_time must be earlier than end_time.")
    if end_before is not None and (
        end_before.tzinfo is None or end_before.utcoffset() is None
    ):
        raise ValueError("end_before must include a timezone.")
    if min_calibrated_score is not None and not 0 <= min_calibrated_score <= 1:
        raise ValueError("min_calibrated_score must be between 0 and 1.")
    if max_calibrated_score is not None and not 0 <= max_calibrated_score <= 1:
        raise ValueError("max_calibrated_score must be between 0 and 1.")
    if (
        min_calibrated_score is not None
        and max_calibrated_score is not None
        and min_calibrated_score > max_calibrated_score
    ):
        raise ValueError("min_calibrated_score cannot exceed max_calibrated_score.")
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")
    for name, value in feature_thresholds.items():
        if value is not None and (not math.isfinite(value) or value < 0):
            raise ValueError(f"{name} must be a finite non-negative number.")


def _incident_filters(
    symbol: str,
    *,
    incident_id: int | None,
    start_time: datetime | None,
    end_time: datetime | None,
    severity: str | None,
    min_calibrated_score: float | None,
    max_calibrated_score: float | None,
    end_before: datetime | None,
    exclude_incident_ids: list[int] | tuple[int, ...],
    feature_thresholds: dict[str, float | None],
) -> list[Any]:
    filters: list[Any] = [
        MarketIncidentRecord.exchange == "binance",
        MarketIncidentRecord.market_type == "spot",
        MarketIncidentRecord.symbol == symbol.upper(),
    ]
    if incident_id is not None:
        filters.append(MarketIncidentRecord.id == incident_id)
    if exclude_incident_ids:
        filters.append(MarketIncidentRecord.id.not_in(exclude_incident_ids))
    if end_before is not None:
        filters.append(MarketIncidentRecord.end_time < end_before)
    if start_time is not None and end_time is not None:
        # Match incidents overlapping the requested half-open interval.
        filters.extend(
            (
                MarketIncidentRecord.end_time >= start_time,
                MarketIncidentRecord.start_time < end_time,
            )
        )
    if severity is not None:
        filters.append(MarketIncidentRecord.severity == severity)
    if min_calibrated_score is not None:
        filters.append(
            MarketIncidentRecord.peak_calibrated_score >= min_calibrated_score
        )
    if max_calibrated_score is not None:
        filters.append(
            MarketIncidentRecord.peak_calibrated_score <= max_calibrated_score
        )

    json_columns = {
        "min_relative_volume": "relative_volume_1m",
        "min_volatility_5m": "volatility_5m",
        "min_volatility_15m": "volatility_15m",
        "min_volatility_1h": "volatility_1h",
        "min_trade_count_ratio": "trade_count_ratio",
    }
    for parameter, key in json_columns.items():
        threshold = feature_thresholds.get(parameter)
        if threshold is not None:
            value = cast(
                MarketIncidentRecord.peak_feature_snapshot[key].astext,
                Float,
            )
            filters.append(value >= threshold)
    return filters


def _context_result(
    *,
    source_type: str,
    source_key: str,
    source_record_id: int | None,
    incident_id: int | None,
    document_path: str | None,
    symbol: str | None,
    source_timestamp: datetime,
    content: str,
    similarity_score: float | None,
    sql_rank: int | None,
    semantic_rank: int | None,
    incident: MarketIncidentRecord | None = None,
) -> RetrievedHistoricalContext:
    if incident is not None:
        source_reference = f"incident:{incident.id}"
        start = incident.start_time
        end = incident.end_time
        severity = incident.severity
        calibrated_score = float(incident.peak_calibrated_score)
    else:
        source_reference = f"document:{document_path}"
        start = None
        end = None
        severity = None
        calibrated_score = None

    rrf_score = 0.0
    if sql_rank is not None:
        rrf_score += 1.0 / (RRF_K + sql_rank)
    if semantic_rank is not None:
        rrf_score += 1.0 / (RRF_K + semantic_rank)

    return RetrievedHistoricalContext(
        source_type=source_type,
        source_key=source_key,
        source_record_id=source_record_id,
        source_reference=source_reference,
        incident_id=incident_id,
        document_path=document_path,
        symbol=symbol,
        source_timestamp=source_timestamp,
        incident_start_time=start,
        incident_end_time=end,
        severity=severity,
        calibrated_score=calibrated_score,
        content=content,
        similarity_score=similarity_score,
        sql_rank=sql_rank,
        semantic_rank=semantic_rank,
        rrf_score=rrf_score,
    )


async def hybrid_historical_search(
    session: AsyncSession,
    embedder: EmbeddingProvider,
    *,
    symbol: str,
    query: str,
    incident_id: int | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    end_before: datetime | None = None,
    exclude_incident_ids: list[int] | tuple[int, ...] = (),
    severity: str | None = None,
    min_calibrated_score: float | None = None,
    max_calibrated_score: float | None = None,
    source_types: tuple[str, ...] = ("incident", "document"),
    min_relative_volume: float | None = None,
    min_volatility_5m: float | None = None,
    min_volatility_15m: float | None = None,
    min_volatility_1h: float | None = None,
    min_trade_count_ratio: float | None = None,
    limit: int = 10,
    as_of: datetime | None = None,
    max_chunks: int | None = None,
) -> HybridRetrievalResponse:
    """Filter exact incident candidates in SQL, then rank semantic chunks.

    Approved research documents are semantic-only sources and are never
    interpreted as authoritative numeric market records.
    """
    if not query or not query.strip():
        raise ValueError("query must not be empty.")
    feature_thresholds = {
        "min_relative_volume": min_relative_volume,
        "min_volatility_5m": min_volatility_5m,
        "min_volatility_15m": min_volatility_15m,
        "min_volatility_1h": min_volatility_1h,
        "min_trade_count_ratio": min_trade_count_ratio,
    }
    _validate_filters(
        start_time=start_time,
        end_time=end_time,
        min_calibrated_score=min_calibrated_score,
        max_calibrated_score=max_calibrated_score,
        end_before=end_before,
        feature_thresholds=feature_thresholds,
        limit=limit,
    )
    if severity is not None and severity not in {"medium", "high", "critical"}:
        raise ValueError("severity must be medium, high, or critical.")
    normalized_source_types = tuple(sorted(set(source_types)))
    if (
        not normalized_source_types
        or any(
            source_type not in {"incident", "document"}
            for source_type in normalized_source_types
        )
    ):
        raise ValueError(
            "source_types must contain incident and/or document."
        )

    normalized_symbol = symbol.upper()
    candidate_limit = min(max(limit * 10, limit), MAX_STRUCTURED_CANDIDATES)
    incidents: list[MarketIncidentRecord] = []
    structured_count = 0
    if "incident" in normalized_source_types:
        filters = _incident_filters(
            normalized_symbol,
            incident_id=incident_id,
            start_time=start_time,
            end_time=end_time,
            severity=severity,
            min_calibrated_score=min_calibrated_score,
            max_calibrated_score=max_calibrated_score,
            end_before=end_before,
            exclude_incident_ids=exclude_incident_ids,
            feature_thresholds=feature_thresholds,
        )
        structured_count = int(
            await session.scalar(
                select(func.count())
                .select_from(MarketIncidentRecord)
                .where(*filters)
            )
            or 0
        )
        incident_statement = (
            select(MarketIncidentRecord)
            .where(*filters)
            .order_by(
                MarketIncidentRecord.peak_calibrated_score.desc(),
                MarketIncidentRecord.start_time.desc(),
                MarketIncidentRecord.id.asc(),
            )
            .limit(candidate_limit)
        )
        incidents = list((await session.scalars(incident_statement)).all())

    incidents_by_id = {incident.id: incident for incident in incidents}
    sql_rank_by_id = {
        incident.id: rank
        for rank, incident in enumerate(incidents, start=1)
    }

    query_vectors = await embedder.embed_texts([query.strip()])
    if len(query_vectors) != 1:
        raise ValueError("Embedding provider returned an unexpected vector count.")
    query_vector = validate_embedding(query_vectors[0])

    semantic_source_filters = []
    if "document" in normalized_source_types:
        semantic_source_filters.append(
            HistoricalKnowledgeChunk.source_type == "document"
        )
    if "incident" in normalized_source_types and incidents_by_id:
        semantic_source_filters.append(
            and_(
                HistoricalKnowledgeChunk.source_type == "incident",
                HistoricalKnowledgeChunk.incident_id.in_(list(incidents_by_id)),
            )
        )
    semantic_source_filter = (
        or_(*semantic_source_filters) if semantic_source_filters else False
    )
    chunk_filters = [
        HistoricalKnowledgeChunk.embedding_model == embedder.model_name,
        semantic_source_filter,
    ]
    chunk_statement = select(HistoricalKnowledgeChunk).where(*chunk_filters)
    if max_chunks:
        chunk_statement = chunk_statement.order_by(
            HistoricalKnowledgeChunk.id.desc()
        ).limit(max_chunks)
    chunk_rows = list((await session.scalars(chunk_statement)).all())

    semantic_candidates = []
    for chunk in chunk_rows:
        try:
            similarity = cosine_similarity(
                query_vector,
                validate_embedding(chunk.embedding),
            )
        except (ValueError, TypeError):
            continue
        semantic_candidates.append((chunk, similarity))

    semantic_candidates.sort(
        key=lambda item: (
            -item[1],
            -item[0].source_timestamp.timestamp(),
            item[0].source_key,
        )
    )
    semantic_candidate_count = len(semantic_candidates)
    semantic_candidates = semantic_candidates[: candidate_limit + limit]
    semantic_rank_by_key = {
        chunk.source_key: rank
        for rank, (chunk, _) in enumerate(semantic_candidates, start=1)
    }

    results_by_key: dict[str, RetrievedHistoricalContext] = {}
    as_of_time = as_of or datetime.now(UTC)

    for chunk, similarity in semantic_candidates:
        incident = (
            incidents_by_id.get(chunk.incident_id)
            if chunk.incident_id is not None
            else None
        )
        sql_rank = (
            sql_rank_by_id.get(chunk.incident_id)
            if chunk.incident_id is not None
            else None
        )
        results_by_key[chunk.source_key] = _context_result(
            source_type=chunk.source_type,
            source_key=chunk.source_key,
            source_record_id=chunk.id,
            incident_id=chunk.incident_id,
            document_path=chunk.document_path,
            symbol=chunk.symbol,
            source_timestamp=chunk.source_timestamp,
            content=chunk.content,
            similarity_score=similarity,
            sql_rank=sql_rank,
            semantic_rank=semantic_rank_by_key[chunk.source_key],
            incident=incident,
        )

    # An SQL-qualified incident remains retrievable before its summary index
    # is built; its source reference remains the persisted incident primary key.
    indexed_incident_ids = {
        chunk.incident_id
        for chunk, _ in semantic_candidates
        if chunk.incident_id is not None
    }
    for incident in incidents:
        if incident.id in indexed_incident_ids:
            continue
        source_key = f"incident:{incident.id}"
        results_by_key[source_key] = _context_result(
            source_type="incident",
            source_key=source_key,
            source_record_id=None,
            incident_id=incident.id,
            document_path=None,
            symbol=incident.symbol,
            source_timestamp=incident.end_time,
            content=build_incident_summary(incident, as_of=as_of_time),
            similarity_score=None,
            sql_rank=sql_rank_by_id[incident.id],
            semantic_rank=None,
            incident=incident,
        )

    ranked_results = sorted(
        results_by_key.values(),
        key=lambda item: (
            -item.rrf_score,
            -(item.similarity_score if item.similarity_score is not None else -1.0),
            item.source_key,
        ),
    )[:limit]

    applied_filters: dict[str, str | float | None] = {
        "incident_id": incident_id,
        "start_time": start_time.isoformat() if start_time else None,
        "end_time": end_time.isoformat() if end_time else None,
        "end_before": end_before.isoformat() if end_before else None,
        "excluded_incident_ids": ",".join(
            str(item) for item in exclude_incident_ids
        ),
        "severity": severity,
        "min_calibrated_score": min_calibrated_score,
        "max_calibrated_score": max_calibrated_score,
        "source_types": ",".join(normalized_source_types),
        **feature_thresholds,
    }
    return HybridRetrievalResponse(
        symbol=normalized_symbol,
        query=query.strip(),
        structured_match_count=structured_count,
        semantic_candidate_count=semantic_candidate_count,
        result_count=len(ranked_results),
        applied_filters=applied_filters,
        results=ranked_results,
    )
