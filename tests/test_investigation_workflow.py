from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select

from pulserisk.investigation.evidence import IncidentNotFoundError
from pulserisk.investigation.graph import (
    InvalidEvidenceReferenceError,
    run_investigation,
    validate_report_sources,
    validate_request_node,
)
from pulserisk.investigation.llm import (
    GroqChatClient,
    GroqConfigurationError,
    GroqProviderError,
)
from pulserisk.investigation.schemas import (
    CitedStatement,
    InvestigationDraft,
)
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.models import (
    Candle,
    HistoricalKnowledgeChunk,
    MarketAlertRecord,
    MarketFeatureRecord,
    MarketIncidentRecord,
    ModelScoreRecord,
)

SYMBOL = "LANGGRAPHCASEUSDT"
BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def add_incident(
    session,
    *,
    start_time,
    severity="high",
    calibrated_score=0.995,
    with_market_evidence=False,
):
    incident = MarketIncidentRecord(
        exchange="binance",
        market_type="spot",
        symbol=SYMBOL,
        start_time=start_time,
        end_time=start_time + timedelta(minutes=2),
        peak_alert_id=9000 + int(start_time.timestamp()) % 1000,
        peak_calibrated_score=calibrated_score,
        severity=severity,
        alert_count=1,
        open=Decimal("100") if with_market_evidence else None,
        high=Decimal("105") if with_market_evidence else None,
        low=Decimal("98") if with_market_evidence else None,
        close=Decimal("104") if with_market_evidence else None,
        price_range=Decimal("7") if with_market_evidence else None,
        base_volume=Decimal("20") if with_market_evidence else None,
        quote_volume=Decimal("2080") if with_market_evidence else None,
        buy_volume=Decimal("13") if with_market_evidence else None,
        sell_volume=Decimal("7") if with_market_evidence else None,
        trade_count=90 if with_market_evidence else None,
        candle_count=1 if with_market_evidence else 0,
        peak_feature_snapshot=(
            {
                "volatility_5m": 0.02,
                "volatility_15m": 0.03,
                "volatility_1h": 0.04,
                "relative_volume_1m": 3.2,
                "volume_imbalance_1m": 0.3,
                "trade_count_ratio": 2.5,
            }
            if with_market_evidence
            else {}
        ),
        detector_metadata={"model_name": "online_iforest", "model_version": "1.0"},
    )
    session.add(incident)
    return incident


async def add_linked_evidence(session, incident):
    score = ModelScoreRecord(
        exchange="binance",
        market_type="spot",
        symbol=SYMBOL,
        feature_time=incident.start_time + timedelta(minutes=1),
        model_name="online_iforest",
        model_version="1.0",
        feature_version="v1",
        score=0.42,
        samples_seen=800,
        feature_snapshot={
            "relative_volume_1m": 3.2,
            "volume_imbalance_1m": 0.3,
        },
        model_parameters={"n_trees": 100},
    )
    session.add(score)
    await session.flush()

    alert = MarketAlertRecord(
        model_score_id=score.id,
        symbol=SYMBOL,
        feature_time=score.feature_time,
        calibrated_score=incident.peak_calibrated_score,
        alert_threshold=0.99,
        severity=incident.severity,
        status="open",
        evidence={
            "raw_score": score.score,
            "samples_seen": score.samples_seen,
            "features": score.feature_snapshot,
        },
        incident_id=incident.id,
    )
    session.add(alert)
    candle = Candle(
        exchange="binance",
        market_type="spot",
        symbol=SYMBOL,
        interval="1m",
        open_time=incident.start_time,
        close_time=incident.start_time + timedelta(minutes=1),
        open=Decimal("100"),
        high=Decimal("105"),
        low=Decimal("98"),
        close=Decimal("104"),
        volume=Decimal("20"),
        quote_volume=Decimal("2080"),
        buy_volume=Decimal("13"),
        sell_volume=Decimal("7"),
        trade_count=90,
        is_finalized=True,
    )
    feature = MarketFeatureRecord(
        exchange="binance",
        market_type="spot",
        symbol=SYMBOL,
        feature_time=incident.start_time + timedelta(minutes=1),
        feature_version="v1",
        log_return_1m=0.002,
        volatility_5m=0.02,
        volatility_15m=0.03,
        volatility_1h=0.04,
        return_1h=0.01,
        relative_volume_1m=3.2,
        volume_imbalance_1m=0.3,
        trade_count_ratio=2.5,
    )
    session.add_all([candle, feature])
    await session.flush()
    return alert, score, candle, feature


class FakeEmbeddingProvider:
    model_name = "investigation-test-embedding"

    async def embed_texts(self, texts):
        return [[1.0, 0.0] for _ in texts]


class FakeInvestigationLLM:
    def __init__(self):
        self.evidence_package = None

    async def generate_report(
        self,
        *,
        question: str,
        evidence_package: dict[str, Any],
    ) -> InvestigationDraft:
        self.evidence_package = evidence_package
        sources = evidence_package["source_registry"]
        current = next(
            item["source_ref"]
            for item in sources
            if item["source_type"] == "incident"
        )
        analytics = next(
            item["source_ref"]
            for item in sources
            if item["source_type"] == "analytics"
            and "summary" in item["source_ref"]
        )
        historical = [
            item["source_ref"]
            for item in sources
            if item["source_type"] == "historical_incident"
        ]
        feature = next(
            (
                item["source_ref"]
                for item in sources
                if item["source_type"] == "feature"
            ),
            current,
        )
        comparisons = (
            [
                CitedStatement(
                    text=(
                        "An earlier incident showed a comparable rise in market "
                        "activity."
                    ),
                    source_refs=[historical[0]],
                )
            ]
            if historical
            else []
        )
        return InvestigationDraft(
            summary=CitedStatement(
                text="The selected incident shows elevated market activity.",
                source_refs=[current],
            ),
            historical_comparisons=comparisons,
            hypotheses=[
                CitedStatement(
                    text=(
                        "Concentrated order flow may have contributed to the "
                        "observed move."
                    ),
                    source_refs=[feature],
                )
            ],
            limitations=[
                CitedStatement(
                    text="The available records do not establish an external catalyst.",
                    source_refs=[analytics],
                )
            ],
            insufficient_evidence=not bool(evidence_package["finalized_candles"]),
        )


@pytest.mark.asyncio
async def test_langgraph_workflow_assembles_sources_excludes_current_and_is_read_only():
    async with SessionFactory() as session:
        try:
            previous = add_incident(
                session,
                start_time=BASE - timedelta(minutes=20),
                severity="high",
                calibrated_score=0.98,
            )
            current = add_incident(
                session,
                start_time=BASE,
                severity="critical",
                calibrated_score=0.999,
                with_market_evidence=True,
            )
            await session.flush()
            await add_linked_evidence(session, current)
            await session.flush()

            counts_before = {}
            for model in (
                MarketIncidentRecord,
                MarketAlertRecord,
                ModelScoreRecord,
                Candle,
                MarketFeatureRecord,
                HistoricalKnowledgeChunk,
            ):
                counts_before[model.__tablename__] = int(
                    await session.scalar(
                        select(func.count()).select_from(model)
                    )
                    or 0
                )

            llm = FakeInvestigationLLM()
            result = await run_investigation(
                session,
                symbol=SYMBOL.lower(),
                incident_id=current.id,
                question=(
                    "What happened and how does it compare with previous incidents?"
                ),
                embedding_provider=FakeEmbeddingProvider(),
                llm_client=llm,
            )

            assert result.symbol == SYMBOL
            assert result.incident_id == current.id
            assert result.observed_facts
            assert result.historical_comparisons
            assert all(
                item.record_id != current.id
                for item in result.source_references
                if item.source_type == "historical_incident"
            )
            assert any(
                item.source_ref == f"incident:{previous.id}"
                for item in result.source_references
            )
            assert llm.evidence_package["historical_retrieval"][
                "current_incident_excluded"
            ] == current.id
            assert llm.evidence_package["finalized_candles"]
            assert llm.evidence_package["market_features"]
            assert llm.evidence_package["model_scores"]
            assert result.summary.source_refs
            assert all(
                source_ref in {item.source_ref for item in result.source_references}
                for statement in [
                    result.summary,
                    *result.historical_comparisons,
                    *result.hypotheses,
                    *result.limitations,
                ]
                for source_ref in statement.source_refs
            )

            counts_after = {}
            for model in (
                MarketIncidentRecord,
                MarketAlertRecord,
                ModelScoreRecord,
                Candle,
                MarketFeatureRecord,
                HistoricalKnowledgeChunk,
            ):
                counts_after[model.__tablename__] = int(
                    await session.scalar(
                        select(func.count()).select_from(model)
                    )
                    or 0
                )
            assert counts_after == counts_before
            assert not session.new
            assert not session.dirty
            assert not session.deleted
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_langgraph_marks_insufficient_evidence_and_lists_missing_records():
    async with SessionFactory() as session:
        try:
            incident = add_incident(
                session,
                start_time=BASE + timedelta(days=2),
                severity="medium",
                calibrated_score=0.97,
            )
            await session.flush()
            llm = FakeInvestigationLLM()

            result = await run_investigation(
                session,
                symbol=SYMBOL,
                incident_id=incident.id,
                question="What happened during this incident?",
                embedding_provider=FakeEmbeddingProvider(),
                llm_client=llm,
            )

            assert result.insufficient_evidence is True
            assert any(
                "No finalized candles" in item
                for item in result.missing_evidence
            )
            assert any(
                "No persisted feature" in item
                for item in result.missing_evidence
            )
            assert any(
                "No prior matching historical incident" in item
                for item in result.missing_evidence
            )
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_langgraph_returns_not_found_for_unknown_incident():
    async with SessionFactory() as session:
        with pytest.raises(IncidentNotFoundError):
            await run_investigation(
                session,
                symbol=SYMBOL,
                incident_id=999999999,
                question="What happened during this incident?",
                embedding_provider=FakeEmbeddingProvider(),
                llm_client=FakeInvestigationLLM(),
            )


def test_report_validation_rejects_invented_and_current_incident_comparison_sources():
    current = SourceReferenceFactory("incident:17", "incident", 17)
    draft = InvestigationDraft(
        summary=CitedStatement(
            text="The current case is elevated.",
            source_refs=["incident:17"],
        ),
        historical_comparisons=[
            CitedStatement(
                text="This case resembles an earlier move.",
                source_refs=["incident:17"],
            )
        ],
    )
    with pytest.raises(InvalidEvidenceReferenceError, match="prior incident"):
        validate_report_sources(
            draft,
            [current],
            current_incident_id=17,
        )

    invalid = InvestigationDraft(
        summary=CitedStatement(
            text="The current case is elevated.",
            source_refs=["incident:missing"],
        )
    )
    with pytest.raises(InvalidEvidenceReferenceError, match="unknown source"):
        validate_report_sources(
            invalid,
            [current],
            current_incident_id=17,
        )


def SourceReferenceFactory(source_ref, source_type, record_id):
    from pulserisk.investigation.schemas import SourceReference

    return SourceReference(
        source_ref=source_ref,
        source_type=source_type,
        record_id=record_id,
        symbol=SYMBOL,
        timestamp=BASE,
        label="Test source",
        excerpt="Persisted source.",
    )


def test_cited_statement_refuses_generated_numeric_market_facts():
    with pytest.raises(ValueError, match="must not generate numeric"):
        CitedStatement(
            text="The anomaly score rose to 0.99.",
            source_refs=["incident:17"],
        )


@pytest.mark.asyncio
async def test_groq_client_fails_clearly_when_api_key_is_missing(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    client = GroqChatClient(api_key="")
    with pytest.raises(GroqConfigurationError, match="GROQ_API_KEY"):
        await client.generate_report(
            question="What happened?",
            evidence_package={},
        )


@pytest.mark.asyncio
async def test_groq_provider_failure_does_not_expose_api_key():
    import httpx

    secret = "do-not-return-this-key"

    async def handler(request):
        assert request.headers["authorization"] == f"Bearer {secret}"
        return httpx.Response(
            401,
            json={"error": {"message": secret}},
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
    ) as http_client:
        client = GroqChatClient(
            api_key=secret,
            model="mock-model",
            http_client=http_client,
        )
        with pytest.raises(GroqProviderError) as error:
            await client.generate_report(
                question="What happened?",
                evidence_package={},
            )

    assert secret not in str(error.value)
    assert "401" in str(error.value)


@pytest.mark.asyncio
async def test_validate_request_node_normalizes_symbol_and_question():
    from pulserisk.investigation.graph import validate_request_node

    result = await validate_request_node(
        {
            "symbol": " btcusdt ",
            "incident_id": 17,
            "question": "  What happened during this incident?  ",
        }
    )

    assert result["symbol"] == "BTCUSDT"
    assert result["incident_id"] == 17
    assert result["question"] == "What happened during this incident?"
    assert result["validated_at"].tzinfo is not None


@pytest.mark.asyncio
async def test_validate_request_node_rejects_invalid_incident_id():
    from pulserisk.investigation.graph import validate_request_node

    with pytest.raises(ValueError, match="positive integer"):
        await validate_request_node(
            {
                "symbol": "BTCUSDT",
                "incident_id": 0,
                "question": "What happened during this incident?",
            }
        )
