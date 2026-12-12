"""FastAPI middleware tests for production trusted-proxy authentication."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from pulserisk.api.main import app


@pytest.fixture
def production_proxy_environment(monkeypatch):
    monkeypatch.setenv("PULSERISK_ENV", "production")
    monkeypatch.setenv("PULSERISK_AUTH_MODE", "trusted_proxy")
    monkeypatch.setenv("PULSERISK_TRUSTED_PROXY_SECRET", "test-shared-secret")


async def test_production_middleware_rejects_requests_without_proxy_identity(
    production_proxy_environment,
):
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.get("/__evaluation_missing_route")

    assert response.status_code == 401
    assert response.json()["detail"] == (
        "Authenticated reverse-proxy identity required."
    )


async def test_production_middleware_accepts_valid_identity_for_non_admin_routes(
    production_proxy_environment,
):
    headers = {
        "X-PulseRisk-Proxy-Token": "test-shared-secret",
        "X-PulseRisk-User": "analyst-1",
        "X-PulseRisk-Role": "user",
    }
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.get(
            "/__evaluation_missing_route",
            headers=headers,
        )

    # 404 demonstrates the request passed authentication middleware.
    assert response.status_code == 404


async def test_production_middleware_rejects_non_admin_monitoring_operation(
    production_proxy_environment,
):
    headers = {
        "X-PulseRisk-Proxy-Token": "test-shared-secret",
        "X-PulseRisk-User": "analyst-1",
        "X-PulseRisk-Role": "user",
    }
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.post("/api/system/start", headers=headers)

    assert response.status_code == 403
    assert response.json()["detail"] == "Administrative role required."


async def test_production_middleware_allows_admin_to_reach_monitoring_handler(
    production_proxy_environment,
):
    headers = {
        "X-PulseRisk-Proxy-Token": "test-shared-secret",
        "X-PulseRisk-User": "operator-1",
        "X-PulseRisk-Role": "admin",
    }
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.post("/api/system/start", headers=headers)

    # The controller is not initialized by ASGITransport without lifespan.
    # 503 proves admin authorization passed and the handler rejected absence
    # of its operational dependency, not the identity.
    assert response.status_code == 503


async def test_production_options_preflight_is_not_blocked_by_auth(
    production_proxy_environment,
):
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.options("/__evaluation_missing_route")

    assert response.status_code != 401


async def test_production_middleware_rejects_incorrect_proxy_secret(
    production_proxy_environment,
):
    headers = {
        "X-PulseRisk-Proxy-Token": "incorrect-secret",
        "X-PulseRisk-User": "analyst-1",
        "X-PulseRisk-Role": "admin",
    }
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.get(
            "/__evaluation_missing_route",
            headers=headers,
        )

    assert response.status_code == 401


async def test_production_liveness_endpoint_is_public_and_database_independent(
    production_proxy_environment,
):
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        response = await client.get("/api/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}
