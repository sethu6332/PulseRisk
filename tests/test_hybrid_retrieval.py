from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from pulserisk.retrieval.hybrid import (
    cosine_similarity,
    hybrid_historical_search,
)
from pulserisk.retrieval.indexing import (
    chunk_text,
    discover_approved_research_documents,
    index_approved_research_documents,
    index_incident_summaries,
)
from pulserisk.retrieval.summaries import build_incident_summary
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.models import (
    Candle,
    HistoricalKnowledgeChunk,
    MarketIncidentRecord,
    ModelScoreRecord,
)

SYMBOL = "HYBRIDRETRIEVALUSDT"
BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


class FakeEmbedder:
    """Deterministic test embedding provider; no network calls."""

    model_name = "fake-semantic-v1"

    async def embed_texts(self, texts):
        results = []
        for text in texts:
            value = text.lower()
            if any(
                token in value
                for token in ("volume", "order-flow", "liquidity", "imbalance")
            ):
                results.append([1.0, 0.0, 0.0])
            elif any(token in value for token in ("rates", "central bank", "macro")):
                results.append([0.0, 1.0, 0.0])
            else:
                results.append([0.0, 0.0, 1.0])
        return results


def add_incident(
    session,
    *,
    minute,
    severity,
    score,
    relative_volume,
    volatility_5m,
    duration_minutes=2,
):
    start_time = BASE + timedelta(minutes=minute)
    incident = MarketIncidentRecord(
        exchange="binance",
        market_type="spot",
        symbol=SYMBOL,
        start_time=start_time,
        end_time=start_time + timedelta(minutes=duration_minutes),
        peak_alert_id=10000 + minute,
        peak_calibrated_score=score,
        severity=severity,
        alert_count=2,
        open="100",
        high="110",
        low="95",
        close="105",
        price_range="15",
        base_volume="40",
        quote_volume="4200",
        buy_volume="25",
        sell_volume="15",
        trade_count=240,
        candle_count=2,
        peak_feature_snapshot={
            "relative_volume_1m": relative_volume,
            "volatility_5m": volatility_5m,
            "volatility_15m": volatility_5m / 2,
            "volatility_1h": volatility_5m / 3,
            "volume_imbalance_1m": 0.2,
            "trade_count_ratio": 3.5,
        },
        detector_metadata={
            "model_name": "online_iforest",
            "model_version": "1.0",
        },
    )
    session.add(incident)
    return incident


def make_summary_incident():
    return SimpleNamespace(
        id=77,
        symbol="BTCUSDT",
        start_time=BASE,
        end_time=BASE + timedelta(minutes=4),
        severity="critical",
        alert_count=3,
        peak_alert_id=990,
        peak_calibrated_score=0.998,
        peak_feature_snapshot={
            "volatility_5m": 0.04,
            "relative_volume_1m": 3.5,
            "trade_count_ratio": 5.0,
        },
        base_volume=100,
        quote_volume=10100,
        buy_volume=70,
        sell_volume=30,
        trade_count=2000,
        outcome_5m_return=0.02,
        outcome_5m_price=102,
        outcome_5m_time=BASE + timedelta(minutes=9),
        outcome_15m_return=None,
        outcome_15m_price=None,
        outcome_15m_time=None,
        outcome_1h_return=None,
        outcome_1h_price=None,
        outcome_1h_time=None,
        detector_metadata={"model_name": "online_iforest", "model_version": "1.0"},
    )


def test_incident_summary_is_deterministic_and_mentions_only_elapsed_outcomes():
    incident = make_summary_incident()
    as_of = BASE + timedelta(minutes=10)

    first = build_incident_summary(incident, as_of=as_of)
    second = build_incident_summary(incident, as_of=as_of)

    assert first == second
    assert "Incident 77 for BTCUSDT" in first
    assert "Severity: critical" in first
    assert "relative_volume_1m=3.5" in first
    assert "buy volume=70" in first
    assert "sell volume=30" in first
    assert "5m return=0.02" in first
    assert "15m return" not in first


def test_chunk_text_is_repeatable_and_applies_overlap():
    text = " ".join(f"word{i}" for i in range(12))
    chunks = chunk_text(text, chunk_words=5, overlap_words=2)

    assert chunks == [
        "word0 word1 word2 word3 word4",
        "word3 word4 word5 word6 word7",
        "word6 word7 word8 word9 word10",
        "word9 word10 word11",
    ]
    assert chunks == chunk_text(text, chunk_words=5, overlap_words=2)


def test_only_markdown_and_text_below_approved_root_are_discovered(tmp_path):
    approved = tmp_path / "docs" / "research" / "approved"
    approved.mkdir(parents=True)
    (approved / "microstructure.md").write_text(
        "# Order flow\nApproved volume research.",
        encoding="utf-8",
    )
    (approved / "notes.txt").write_text("Approved rates note.", encoding="utf-8")
    (approved / "ignore.pdf").write_bytes(b"not markdown")
    (tmp_path / "docs" / "research").mkdir(exist_ok=True)
    (tmp_path / "docs" / "research" / "draft.md").write_text(
        "Not approved.",
        encoding="utf-8",
    )

    documents = discover_approved_research_documents(project_root=tmp_path)

    assert [item.document_path for item in documents] == [
        "docs/research/approved/microstructure.md",
        "docs/research/approved/notes.txt",
    ]
    assert all(item.source_timestamp.tzinfo is not None for item in documents)


def test_cosine_similarity_rejects_mismatched_vectors():
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    with pytest.raises(ValueError, match="dimensions"):
        cosine_similarity([1.0], [1.0, 0.0])


@pytest.mark.asyncio
async def test_indexing_is_idempotent_and_stores_only_incidents_and_approved_docs(
    tmp_path,
):
    approved = tmp_path / "docs" / "research" / "approved"
    approved.mkdir(parents=True)
    (approved / "order-flow.md").write_text(
        "Approved order-flow research discusses liquidity and volume imbalance.",
        encoding="utf-8",
    )
    (tmp_path / "docs" / "research" / "private-draft.md").write_text(
        "This document is not approved.",
        encoding="utf-8",
    )
    embedder = FakeEmbedder()

    async with SessionFactory() as session:
        try:
            incident = add_incident(
                session,
                minute=0,
                severity="critical",
                score=0.998,
                relative_volume=4.2,
                volatility_5m=0.04,
            )
            session.add(
                Candle(
                    exchange="binance",
                    market_type="spot",
                    symbol=SYMBOL,
                    interval="1m",
                    open_time=BASE,
                    close_time=BASE + timedelta(minutes=1),
                    open="100",
                    high="101",
                    low="99",
                    close="100",
                    volume="1",
                    quote_volume="100",
                    buy_volume="0.5",
                    sell_volume="0.5",
                    trade_count=10,
                    is_finalized=True,
                )
            )
            session.add(
                ModelScoreRecord(
                    exchange="binance",
                    market_type="spot",
                    symbol=SYMBOL,
                    feature_time=BASE + timedelta(minutes=1),
                    model_name="online_iforest",
                    model_version="1.0",
                    feature_version="v1",
                    score=0.8,
                    samples_seen=100,
                    feature_snapshot={"relative_volume_1m": 3.0},
                    model_parameters={},
                )
            )
            await session.flush()

            incident_count = await index_incident_summaries(
                session,
                embedder,
                as_of=BASE + timedelta(hours=2),
            )
            document_count = await index_approved_research_documents(
                session,
                embedder,
                project_root=tmp_path,
            )
            repeated_incident_count = await index_incident_summaries(
                session,
                embedder,
                as_of=BASE + timedelta(hours=2),
            )
            repeated_document_count = await index_approved_research_documents(
                session,
                embedder,
                project_root=tmp_path,
            )

            rows = list(
                (
                    await session.scalars(
                        select(HistoricalKnowledgeChunk).order_by(
                            HistoricalKnowledgeChunk.source_key.asc()
                        )
                    )
                ).all()
            )
            assert incident_count == 1
            assert document_count == 1
            assert repeated_incident_count == 0
            assert repeated_document_count == 0
            assert len(rows) == 2
            assert {item.source_type for item in rows} == {"incident", "document"}
            incident_chunk = next(
                item for item in rows if item.incident_id
            )
            assert incident_chunk.incident_id == incident.id
            assert next(
                item for item in rows if item.document_path
            ).document_path == "docs/research/approved/order-flow.md"
            assert all(item.embedding_model == embedder.model_name for item in rows)
            assert await session.scalar(
                select(func.count()).select_from(HistoricalKnowledgeChunk)
            ) == 2
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_hybrid_search_applies_exact_sql_filters_then_semantic_ranking(
    tmp_path,
):
    approved = tmp_path / "docs" / "research" / "approved"
    approved.mkdir(parents=True)
    (approved / "order-flow.md").write_text(
        "Approved order-flow research on liquidity and volume imbalance.",
        encoding="utf-8",
    )
    embedder = FakeEmbedder()

    async with SessionFactory() as session:
        try:
            included = add_incident(
                session,
                minute=0,
                severity="critical",
                score=0.998,
                relative_volume=4.2,
                volatility_5m=0.04,
            )
            excluded = add_incident(
                session,
                minute=5,
                severity="medium",
                score=0.91,
                relative_volume=1.1,
                volatility_5m=0.005,
            )
            await session.flush()

            await index_incident_summaries(
                session,
                embedder,
                as_of=BASE + timedelta(hours=1),
            )
            await index_approved_research_documents(
                session,
                embedder,
                project_root=tmp_path,
            )

            result = await hybrid_historical_search(
                session,
                embedder,
                symbol=SYMBOL,
                query="volume and order-flow imbalance",
                start_time=BASE - timedelta(minutes=1),
                end_time=BASE + timedelta(minutes=10),
                severity="critical",
                min_calibrated_score=0.98,
                min_relative_volume=3.0,
                min_volatility_5m=0.02,
                limit=10,
            )

            incident_results = [
                item for item in result.results if item.incident_id is not None
            ]
            document_results = [
                item for item in result.results if item.document_path is not None
            ]
            assert result.structured_match_count == 1
            assert result.semantic_candidate_count == 2
            assert len(incident_results) == 1
            assert incident_results[0].incident_id == included.id
            assert incident_results[0].incident_id != excluded.id
            assert incident_results[0].sql_rank == 1
            assert incident_results[0].semantic_rank is not None
            assert incident_results[0].similarity_score == pytest.approx(1.0)
            assert incident_results[0].rrf_score > 0
            assert incident_results[0].source_timestamp == included.end_time
            assert incident_results[0].source_reference == f"incident:{included.id}"
            assert len(document_results) == 1
            assert document_results[0].document_path == (
                "docs/research/approved/order-flow.md"
            )
            assert document_results[0].incident_id is None
            assert document_results[0].source_timestamp is not None
            assert document_results[0].similarity_score == pytest.approx(1.0)
            assert result.applied_filters["min_relative_volume"] == 3.0

            focused = await hybrid_historical_search(
                session,
                embedder,
                symbol=SYMBOL,
                query="volume and order-flow imbalance",
                incident_id=included.id,
                limit=10,
            )
            assert focused.structured_match_count == 1
            assert all(
                item.incident_id in {None, included.id}
                for item in focused.results
            )
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_sql_qualified_incident_is_returned_before_its_summary_is_indexed():
    embedder = FakeEmbedder()

    async with SessionFactory() as session:
        try:
            incident = add_incident(
                session,
                minute=0,
                severity="high",
                score=0.99,
                relative_volume=2.5,
                volatility_5m=0.03,
            )
            await session.flush()

            result = await hybrid_historical_search(
                session,
                embedder,
                symbol=SYMBOL,
                query="market volatility",
                severity="high",
                limit=5,
            )

            assert result.structured_match_count == 1
            assert result.result_count == 1
            row = result.results[0]
            assert row.incident_id == incident.id
            assert row.source_record_id is None
            assert row.semantic_rank is None
            assert row.similarity_score is None
            assert row.sql_rank == 1
            assert "Incident" in row.content
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_hybrid_search_rejects_invalid_exact_filters():
    async with SessionFactory() as session:
        with pytest.raises(ValueError, match="cannot exceed"):
            await hybrid_historical_search(
                session,
                FakeEmbedder(),
                symbol=SYMBOL,
                query="incident",
                min_calibrated_score=0.99,
                max_calibrated_score=0.9,
            )


@pytest.mark.asyncio
async def test_hybrid_search_excludes_selected_incident_and_returns_older_history():
    embedder = FakeEmbedder()

    async with SessionFactory() as session:
        try:
            current = add_incident(
                session,
                minute=10,
                severity="critical",
                score=0.999,
                relative_volume=4.0,
                volatility_5m=0.05,
            )
            earlier = add_incident(
                session,
                minute=0,
                severity="high",
                score=0.98,
                relative_volume=3.0,
                volatility_5m=0.03,
            )
            later = add_incident(
                session,
                minute=20,
                severity="high",
                score=0.97,
                relative_volume=2.0,
                volatility_5m=0.02,
            )
            await session.flush()

            result = await hybrid_historical_search(
                session,
                embedder,
                symbol=SYMBOL,
                query="volume expansion order flow",
                end_before=current.start_time,
                exclude_incident_ids=[current.id],
                limit=10,
            )

            assert result.structured_match_count == 1
            assert [item.incident_id for item in result.results] == [earlier.id]
            assert current.id not in {
                item.incident_id for item in result.results
            }
            assert later.id not in {
                item.incident_id for item in result.results
            }
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_hybrid_retrieval_can_evaluate_incidents_and_documents_independently(
    tmp_path,
):
    approved = tmp_path / "docs" / "research" / "approved"
    approved.mkdir(parents=True)
    (approved / "market-microstructure.md").write_text(
        "Approved volume imbalance and order-flow research.",
        encoding="utf-8",
    )
    embedder = FakeEmbedder()

    async with SessionFactory() as session:
        try:
            incident = add_incident(
                session,
                minute=31,
                severity="critical",
                score=0.998,
                relative_volume=3.2,
                volatility_5m=0.03,
            )
            await session.flush()
            await index_incident_summaries(
                session, embedder, as_of=BASE + timedelta(hours=2)
            )
            await index_approved_research_documents(
                session, embedder, project_root=tmp_path
            )

            incidents_only = await hybrid_historical_search(
                session,
                embedder,
                symbol=SYMBOL,
                query="volume imbalance and order-flow",
                source_types=("incident",),
                limit=10,
            )
            documents_only = await hybrid_historical_search(
                session,
                embedder,
                symbol=SYMBOL,
                query="volume imbalance and order-flow",
                source_types=("document",),
                limit=10,
            )

            assert incidents_only.structured_match_count == 1
            assert incidents_only.results
            assert all(
                item.source_type == "incident"
                for item in incidents_only.results
            )
            assert incidents_only.results[0].incident_id == incident.id

            assert documents_only.structured_match_count == 0
            assert documents_only.results
            assert all(
                item.source_type == "document"
                for item in documents_only.results
            )
            assert all(item.incident_id is None for item in documents_only.results)
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_research_only_retrieval_returns_no_candidates_for_empty_index():
    async with SessionFactory() as session:
        try:
            result = await hybrid_historical_search(
                session,
                FakeEmbedder(),
                symbol=SYMBOL,
                query="approved research about liquidity",
                source_types=("document",),
                limit=5,
            )
            assert result.structured_match_count == 0
            assert result.semantic_candidate_count == 0
            assert result.results == []
        finally:
            await session.rollback()
