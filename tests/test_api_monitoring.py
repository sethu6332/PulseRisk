import asyncio
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from pulserisk.monitoring import MonitoringLifecycleController, WORKER_NAMES


@pytest.mark.asyncio
async def test_monitoring_api_exposes_status_start_and_stop(monkeypatch):
    from pulserisk.api import main

    waiter = asyncio.Event()

    async def hold(session):
        await waiter.wait()

    async def load_boundaries():
        return None, None

    controller = MonitoringLifecycleController(
        boundary_loader=load_boundaries,
        worker_runners={name: hold for name in WORKER_NAMES},
        poll_interval=0.01,
    )
    previous = getattr(main.app.state, "monitoring_controller", None)
    main.app.state.monitoring_controller = controller

    try:
        async with AsyncClient(
            transport=ASGITransport(app=main.app),
            base_url="http://test",
        ) as client:
            initial = await client.get("/api/system/status")
            started = await client.post("/api/system/start")
            duplicate = await client.post("/api/system/start")
            active = await client.get("/api/system/status")
            stopped = await client.post("/api/system/stop")

        assert initial.status_code == 200
        assert initial.json()["state"] == "stopped"
        assert started.status_code == 200
        assert set(started.json()["workers"]) == set(WORKER_NAMES)
        assert duplicate.status_code == 409
        assert active.json()["state"] == "running"
        assert stopped.status_code == 200
        assert stopped.json()["state"] == "stopped"
    finally:
        await controller.stop()
        if previous is None:
            delattr(main.app.state, "monitoring_controller")
        else:
            main.app.state.monitoring_controller = previous


@pytest.mark.asyncio
async def test_monitoring_start_api_reports_session_initialization_failure():
    from pulserisk.api import main

    async def fail_boundaries():
        raise RuntimeError("database unavailable")

    controller = MonitoringLifecycleController(boundary_loader=fail_boundaries)
    previous = getattr(main.app.state, "monitoring_controller", None)
    main.app.state.monitoring_controller = controller
    try:
        async with AsyncClient(
            transport=ASGITransport(app=main.app),
            base_url="http://test",
        ) as client:
            response = await client.post("/api/system/start")
        assert response.status_code == 503
    finally:
        await controller.stop()
        if previous is None:
            delattr(main.app.state, "monitoring_controller")
        else:
            main.app.state.monitoring_controller = previous


@pytest.mark.asyncio
async def test_fastapi_shutdown_stops_workers_and_closes_database(monkeypatch):
    from pulserisk.api import main

    ticker_waiter = asyncio.Event()
    worker_waiter = asyncio.Event()

    async def hold(session):
        await worker_waiter.wait()

    async def load_boundaries():
        return None, None

    controller = MonitoringLifecycleController(
        boundary_loader=load_boundaries,
        worker_runners={name: hold for name in WORKER_NAMES},
    )

    async def fake_price_feed(stream, cache):
        await ticker_waiter.wait()

    database_close = AsyncMock()
    monkeypatch.setattr(main, "MonitoringLifecycleController", lambda: controller)
    monkeypatch.setattr(main, "run_live_price_feed", fake_price_feed)
    monkeypatch.setattr(main, "close_database", database_close)

    previous = getattr(main.app.state, "monitoring_controller", None)
    async with main.lifespan(main.app):
        await controller.start()
        assert controller.status()["state"] == "running"

    assert controller.status()["state"] == "stopped"
    database_close.assert_awaited_once()
    if previous is None:
        delattr(main.app.state, "monitoring_controller")
    else:
        main.app.state.monitoring_controller = previous


@pytest.mark.asyncio
async def test_monitoring_api_returns_503_when_lifespan_controller_is_missing():
    from pulserisk.api import main

    previous = getattr(main.app.state, "monitoring_controller", None)
    if hasattr(main.app.state, "monitoring_controller"):
        delattr(main.app.state, "monitoring_controller")
    try:
        async with AsyncClient(
            transport=ASGITransport(app=main.app),
            base_url="http://test",
        ) as client:
            response = await client.get("/api/system/status")
        assert response.status_code == 503
    finally:
        if previous is not None:
            main.app.state.monitoring_controller = previous
