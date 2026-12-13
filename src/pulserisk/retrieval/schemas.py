"""Typed responses for traceable hybrid historical retrieval."""

from datetime import datetime

from pydantic import BaseModel


class RetrievedHistoricalContext(BaseModel):
    source_type: str
    source_key: str
    source_record_id: int | None
    source_reference: str
    incident_id: int | None
    document_path: str | None
    symbol: str | None
    source_timestamp: datetime
    incident_start_time: datetime | None
    incident_end_time: datetime | None
    severity: str | None
    calibrated_score: float | None
    content: str
    similarity_score: float | None
    sql_rank: int | None
    semantic_rank: int | None
    rrf_score: float


class HybridRetrievalResponse(BaseModel):
    symbol: str
    query: str
    structured_match_count: int
    semantic_candidate_count: int
    result_count: int
    applied_filters: dict[str, str | float | None]
    results: list[RetrievedHistoricalContext]
