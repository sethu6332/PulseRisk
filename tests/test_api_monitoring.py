import asyncio
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from pulserisk.monitoring import WORKER_NAMES, MonitoringLifecycleController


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

    worker_waiter = asyncio.Event()

    async def hold(session):
        await worker_waiter.wait()

    async def load_boundaries():
        return None, None

    controller = MonitoringLifecycleController(
        boundary_loader=load_boundaries,
        worker_runners={name: hold for name in WORKER_NAMES},
    )

    database_close = AsyncMock()
    monkeypatch.setattr(
        main, "MonitoringLifecycleController", lambda **kwargs: controller
    )
    monkeypatch.setattr(main, "close_database", database_close)

    previous = getattr(main.app.state, "monitoring_controller", None)
    async with main.lifespan(main.app):
        assert controller.status()["active_count"] == 0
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


async def test_independent_pipeline_controls(monkeypatch):
    from pulserisk.api import main

    started = []

    async def hold(session):
        started.append(session.session_id)
        await asyncio.Event().wait()

    controller = MonitoringLifecycleController(
        boundary_loader=AsyncMock(return_value=(None, None)),
        worker_runners={name: hold for name in WORKER_NAMES},
    )
    monkeypatch.setattr(
        main.app.state, "monitoring_controller", controller, raising=False
    )
    try:
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://test"
        ) as client:
            async def action(verb, name=None):
                params = {"worker": name} if name else {}
                return await client.post(f"/api/system/{verb}", params=params)

            assert (await action("start", "unknown")).status_code == 422
            one = (await action("start", WORKER_NAMES[0])).json()
            assert one["active_count"] == 1
            assert one["workers"][WORKER_NAMES[1]]["status"] == "stopped"
            assert (await action("start", WORKER_NAMES[0])).status_code == 409
            both = (await action("start", WORKER_NAMES[1])).json()
            assert both["active_count"] == 2
            assert both["session_id"] != one["session_id"]
            partial = (await action("stop", WORKER_NAMES[0])).json()
            assert partial["active_count"] == 1
            assert partial["workers"][WORKER_NAMES[1]]["status"] == "running"
            full = (await action("start")).json()
            assert full["active_count"] == 4
            await asyncio.sleep(0)
            assert len(started) == 5
            assert (await action("stop", WORKER_NAMES[2])).json()["active_count"] == 3
            assert (await action("stop")).json()["active_count"] == 0
    finally:
        await controller.stop()


@pytest.mark.parametrize("stop_all", [True, False])
async def test_ticker_stop_immediately_clears_live_quote(monkeypatch, stop_all):
    import json
    import time

    from pulserisk.api import main
    from pulserisk.ingestion.ticker import BinanceTickerStream, LivePriceCache

    closed = asyncio.Event()

    async def messages(stream):
        try:
            yield json.dumps({
                "e": "24hrTicker", "s": stream.symbol, "c": "123",
                "E": int(time.time() * 1000),
            })
            await asyncio.Event().wait()
        finally:
            closed.set()

    monkeypatch.setattr(BinanceTickerStream, "messages", messages)
    cache = LivePriceCache()
    loader = AsyncMock()
    controller = MonitoringLifecycleController(
        price_cache=cache, boundary_loader=loader
    )
    monkeypatch.setattr(
        main.app.state, "monitoring_controller", controller, raising=False
    )
    params = {"worker": "live_price_ticker"}
    try:
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://test"
        ) as client:
            response = await client.post("/api/system/start", params=params)
            assert response.json()["active_count"] == 1
            assert response.json()["first_live_candle_open_time"] is None
            await asyncio.sleep(0)
            assert cache.get_fresh("BTCUSDT").price == 123
            loader.assert_not_awaited()
            result = await client.post(
                "/api/system/stop", params={} if stop_all else params
            )
            assert result.json()["active_count"] == 0
            assert closed.is_set()
            assert cache.latest("BTCUSDT") is None
    finally:
        await controller.stop()
