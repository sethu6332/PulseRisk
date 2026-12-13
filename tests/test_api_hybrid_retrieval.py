from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from pulserisk.api.main import (
    market_historical_retrieval_search,
)
from pulserisk.retrieval.embeddings import EmbeddingProviderError
from pulserisk.retrieval.schemas import (
    HybridRetrievalResponse,
    RetrievedHistoricalContext,
)

BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


class FakeEmbedder:
    model_name = "api-fake"

    async def embed_texts(self, texts):
        return [[1.0, 0.0] for _ in texts]


def response():
    result = RetrievedHistoricalContext(
        source_type="incident",
        source_key="incident:9",
        source_record_id=11,
        source_reference="incident:9",
        incident_id=9,
        document_path=None,
        symbol="BTCUSDT",
        source_timestamp=BASE,
        incident_start_time=BASE,
        incident_end_time=BASE + timedelta(minutes=2),
        severity="critical",
        calibrated_score=0.998,
        content="Incident 9: volume expansion and volatility spike.",
        similarity_score=0.99,
        sql_rank=1,
        semantic_rank=1,
        rrf_score=2 / 61,
    )
    return HybridRetrievalResponse(
        symbol="BTCUSDT",
        query="volume expansion",
        structured_match_count=1,
        semantic_candidate_count=1,
        result_count=1,
        applied_filters={"severity": "critical"},
        results=[result],
    )


@pytest.mark.asyncio
async def test_retrieval_endpoint_passes_exact_filters_to_hybrid_service(monkeypatch):
    from pulserisk.api import main

    service = AsyncMock(return_value=response())
    monkeypatch.setattr(main, "hybrid_historical_search", service)
    session = object()
    embedder = FakeEmbedder()

    result = await market_historical_retrieval_search(
        "btcusdt",
        session,
        "volume expansion",
        embedder,
        incident_id=9,
        severity="critical",
        min_calibrated_score=0.98,
        min_relative_volume=2.5,
        limit=7,
    )

    assert result == response()
    kwargs = service.await_args.kwargs
    assert kwargs["incident_id"] == 9
    assert kwargs["severity"] == "critical"
    assert kwargs["min_calibrated_score"] == 0.98
    assert kwargs["min_relative_volume"] == 2.5
    assert kwargs["limit"] == 7


@pytest.mark.asyncio
async def test_retrieval_endpoint_maps_embedding_provider_failure_to_503(monkeypatch):
    from pulserisk.api import main

    monkeypatch.setattr(
        main,
        "hybrid_historical_search",
        AsyncMock(side_effect=EmbeddingProviderError("Ollama offline")),
    )

    with pytest.raises(HTTPException) as error:
        await market_historical_retrieval_search(
            "BTCUSDT",
            object(),
            "incident volume",
            FakeEmbedder(),
        )

    assert error.value.status_code == 503
    assert "Ollama offline" in error.value.detail


@pytest.mark.asyncio
async def test_retrieval_endpoint_maps_invalid_filter_to_422(monkeypatch):
    from pulserisk.api import main

    monkeypatch.setattr(
        main,
        "hybrid_historical_search",
        AsyncMock(side_effect=ValueError("min_calibrated_score cannot exceed max")),
    )

    with pytest.raises(HTTPException) as error:
        await market_historical_retrieval_search(
            "BTCUSDT",
            object(),
            "incident volume",
            FakeEmbedder(),
            min_calibrated_score=0.99,
            max_calibrated_score=0.9,
        )

    assert error.value.status_code == 422


@pytest.mark.asyncio
async def test_fastapi_retrieval_endpoint_validates_query_and_limit():
    from httpx import ASGITransport, AsyncClient

    from pulserisk.api.main import (
        app,
        get_retrieval_embedding_provider,
    )
    from pulserisk.storage.database import get_session

    async def override_session():
        yield object()

    previous_session = app.dependency_overrides.get(get_session)
    previous_embedder = app.dependency_overrides.get(
        get_retrieval_embedding_provider
    )
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_retrieval_embedding_provider] = FakeEmbedder
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            empty_query = await client.get(
                "/api/markets/BTCUSDT/retrieval/search",
                params={"query": "", "limit": 5},
            )
            invalid_limit = await client.get(
                "/api/markets/BTCUSDT/retrieval/search",
                params={"query": "volatility", "limit": 0},
            )
    finally:
        if previous_session is None:
            app.dependency_overrides.pop(get_session, None)
        else:
            app.dependency_overrides[get_session] = previous_session
        if previous_embedder is None:
            app.dependency_overrides.pop(
                get_retrieval_embedding_provider,
                None,
            )
        else:
            app.dependency_overrides[
                get_retrieval_embedding_provider
            ] = previous_embedder

    assert empty_query.status_code == 422
    assert invalid_limit.status_code == 422
