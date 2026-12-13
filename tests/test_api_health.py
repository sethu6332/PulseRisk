import pytest
from httpx import ASGITransport, AsyncClient

from pulserisk.api.main import app
from pulserisk.storage.database import get_session


class HealthySession:
    async def execute(self, statement):
        return 1


class UnhealthySession:
    async def execute(self, statement):
        raise RuntimeError("private database diagnostic must not be returned")


@pytest.mark.asyncio
async def test_readiness_returns_database_status():
    async def override_session():
        yield HealthySession()
    app.dependency_overrides[get_session] = override_session
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            response = await client.get("/api/health/ready")
    finally:
        app.dependency_overrides.pop(get_session, None)
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "components": {"database": "ok"},
    }


@pytest.mark.asyncio
async def test_readiness_hides_internal_database_errors():
    async def override_session():
        yield UnhealthySession()
    app.dependency_overrides[get_session] = override_session
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            response = await client.get("/api/health/ready")
    finally:
        app.dependency_overrides.pop(get_session, None)
    assert response.status_code == 503
    assert response.json() == {"detail": "Service is not ready."}
    assert "private database diagnostic" not in response.text
