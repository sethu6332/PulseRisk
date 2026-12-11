from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from pulserisk.investigation.graph import InvalidEvidenceReferenceError
from pulserisk.investigation.llm import (
    GroqConfigurationError,
    GroqProviderError,
)
from pulserisk.api.main import investigate_market_incident
from pulserisk.investigation.evidence import IncidentNotFoundError
from pulserisk.investigation.schemas import (
    CitedStatement,
    InvestigationResponse,
    ObservedFact,
    SourceReference,
)

BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def make_report():
    source = SourceReference(
        source_ref="incident:17",
        source_type="incident",
        record_id=17,
        symbol="BTCUSDT",
        timestamp=BASE,
        label="Incident #17",
        excerpt="Critical market incident.",
    )
    return InvestigationResponse(
        symbol="BTCUSDT",
        incident_id=17,
        question="What happened during this incident?",
        summary=CitedStatement(
            text="The selected incident includes abnormal market activity.",
            source_refs=["incident:17"],
        ),
        observed_facts=[
            ObservedFact(
                category="incident",
                label="Severity",
                value="critical",
                source_refs=["incident:17"],
            )
        ],
        historical_comparisons=[],
        hypotheses=[],
        limitations=[],
        missing_evidence=[],
        insufficient_evidence=False,
        source_references=[source],
        generated_at=BASE,
    )


class FakeEmbedder:
    model_name = "api-test"

    async def embed_texts(self, texts):
        return [[1.0, 0.0] for _ in texts]


class FakeLLM:
    pass


@pytest.mark.asyncio
async def test_investigation_endpoint_returns_report_and_passes_question(monkeypatch):
    from pulserisk.api import main

    runner = AsyncMock(return_value=make_report())
    monkeypatch.setattr(main, "run_investigation", runner)

    result = await investigate_market_incident(
        "btcusdt",
        17,
        main.InvestigationRequest(
            question="What happened during this incident?"
        ),
        object(),
        FakeEmbedder(),
        FakeLLM(),
    )

    assert result == make_report()
    assert runner.await_args.kwargs["symbol"] == "btcusdt"
    assert runner.await_args.kwargs["incident_id"] == 17
    assert runner.await_args.kwargs["question"] == "What happened during this incident?"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "expected_status"),
    [
        (IncidentNotFoundError("missing"), 404),
        (GroqConfigurationError("GROQ_API_KEY missing"), 503),
        (GroqProviderError("provider unavailable"), 503),
        (InvalidEvidenceReferenceError("bad citation"), 502),
        (ValueError("invalid question"), 422),
    ],
)
async def test_investigation_endpoint_maps_workflow_failures(
    monkeypatch,
    failure,
    expected_status,
):
    from pulserisk.api import main

    monkeypatch.setattr(
        main,
        "run_investigation",
        AsyncMock(side_effect=failure),
    )

    with pytest.raises(HTTPException) as error:
        await investigate_market_incident(
            "BTCUSDT",
            17,
            main.InvestigationRequest(
                question="What happened during this incident?"
            ),
            object(),
            FakeEmbedder(),
            FakeLLM(),
        )

    assert error.value.status_code == expected_status
    assert "do-not-return-this-key" not in str(error.value.detail)
    assert "your-groq-api-key" not in str(error.value.detail)


@pytest.mark.asyncio
async def test_fastapi_investigation_route_validates_request_and_returns_report(
    monkeypatch,
):
    from httpx import ASGITransport, AsyncClient

    from pulserisk.api import main
    from pulserisk.storage.database import get_session

    async def override_session():
        yield object()

    async def fake_run(*args, **kwargs):
        return make_report()

    monkeypatch.setattr(main, "run_investigation", fake_run)
    dependency_overrides = {
        get_session: override_session,
        main.get_retrieval_embedding_provider: FakeEmbedder,
        main.get_investigation_llm_client: FakeLLM,
    }
    previous = {
        dependency: main.app.dependency_overrides.get(dependency)
        for dependency in dependency_overrides
    }
    main.app.dependency_overrides.update(dependency_overrides)

    try:
        async with AsyncClient(
            transport=ASGITransport(app=main.app),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/api/markets/BTCUSDT/incidents/17/investigate",
                json={"question": "What happened during this incident?"},
            )
            invalid = await client.post(
                "/api/markets/BTCUSDT/incidents/17/investigate",
                json={"question": "no"},
            )
    finally:
        for dependency, original in previous.items():
            if original is None:
                main.app.dependency_overrides.pop(dependency, None)
            else:
                main.app.dependency_overrides[dependency] = original

    assert response.status_code == 200
    payload = response.json()
    assert payload["symbol"] == "BTCUSDT"
    assert payload["incident_id"] == 17
    assert payload["summary"]["source_refs"] == ["incident:17"]
    assert payload["observed_facts"][0]["value"] == "critical"
    assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_fastapi_investigation_route_maps_missing_incident_to_404(monkeypatch):
    from httpx import ASGITransport, AsyncClient

    from pulserisk.api import main
    from pulserisk.investigation.evidence import IncidentNotFoundError
    from pulserisk.storage.database import get_session

    async def override_session():
        yield object()

    async def fake_run(*args, **kwargs):
        raise IncidentNotFoundError("missing")

    monkeypatch.setattr(main, "run_investigation", fake_run)
    dependencies = {
        get_session: override_session,
        main.get_retrieval_embedding_provider: FakeEmbedder,
        main.get_investigation_llm_client: FakeLLM,
    }
    previous = {
        dependency: main.app.dependency_overrides.get(dependency)
        for dependency in dependencies
    }
    main.app.dependency_overrides.update(dependencies)

    try:
        async with AsyncClient(
            transport=ASGITransport(app=main.app),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/api/markets/BTCUSDT/incidents/999999/investigate",
                json={"question": "What happened during this incident?"},
            )
    finally:
        for dependency, original in previous.items():
            if original is None:
                main.app.dependency_overrides.pop(dependency, None)
            else:
                main.app.dependency_overrides[dependency] = original

    assert response.status_code == 404
    assert response.json()["detail"] == "Incident not found."
