import asyncio
from datetime import UTC, datetime

import pytest

from pulserisk.monitoring import (
    WORKER_NAMES,
    MonitoringAlreadyRunning,
    MonitoringLifecycleController,
    ceil_to_minute,
)


def runners_for(waiter):
    async def hold(session):
        await waiter.wait()

    return {name: hold for name in WORKER_NAMES}


@pytest.mark.asyncio
async def test_start_prevents_duplicate_workers_and_stop_is_graceful():
    waiter = asyncio.Event()

    async def load_boundaries():
        return None, None

    controller = MonitoringLifecycleController(
        boundary_loader=load_boundaries,
        worker_runners=runners_for(waiter),
        poll_interval=0.01,
    )

    started = await controller.start()
    assert started["state"] == "running"
    assert set(started["workers"]) == set(WORKER_NAMES)

    await asyncio.sleep(0)
    assert all(
        item["status"] == "running"
        for item in controller.status()["workers"].values()
    )

    with pytest.raises(MonitoringAlreadyRunning):
        await controller.start()

    stopped = await controller.stop()
    assert stopped["state"] == "stopped"
    assert all(
        item["status"] == "stopped"
        for item in stopped["workers"].values()
    )


@pytest.mark.asyncio
async def test_worker_crash_marks_session_failed_and_cancels_siblings():
    waiter = asyncio.Event()

    async def fail(_session):
        raise RuntimeError("simulated ingestion failure")

    async def hold(_session):
        await waiter.wait()

    controller = MonitoringLifecycleController(
        boundary_loader=lambda: _empty_boundaries(),
        worker_runners={
            "kline_ingestion": fail,
            "feature_processing": hold,
            "anomaly_detection": hold,
            "live_price_ticker": hold,
        },
        poll_interval=0.01,
    )

    await controller.start()
    for _ in range(20):
        if controller.status()["state"] == "failed":
            break
        await asyncio.sleep(0.01)

    failed = controller.status()
    assert failed["state"] == "failed"
    assert failed["workers"]["kline_ingestion"]["status"] == "failed"
    assert "simulated ingestion failure" in failed["last_error"]
    await controller.stop()
    stopped = controller.status()
    assert stopped["workers"]["feature_processing"]["status"] == "stopped"
    assert stopped["workers"]["anomaly_detection"]["status"] == "stopped"


async def _empty_boundaries():
    return None, None


def test_ceil_to_minute_uses_next_boundary_for_partial_minute():
    value = datetime(2026, 12, 12, 10, 15, 22, 123, tzinfo=UTC)
    assert ceil_to_minute(value) == datetime(2026, 12, 12, 10, 16, tzinfo=UTC)


def test_ceil_to_minute_keeps_exact_boundary():
    value = datetime(2026, 12, 12, 10, 15, tzinfo=UTC)
    assert ceil_to_minute(value) == value


@pytest.mark.asyncio
async def test_session_boundary_is_after_persisted_candle_and_feature_watermarks():
    now = datetime(2026, 12, 12, 10, 15, 22, tzinfo=UTC)
    latest_candle = datetime(2026, 12, 12, 10, 15, tzinfo=UTC)
    latest_feature = datetime(2026, 12, 12, 10, 16, tzinfo=UTC)
    waiter = asyncio.Event()

    async def load_boundaries():
        return latest_candle, latest_feature

    controller = MonitoringLifecycleController(
        boundary_loader=load_boundaries,
        worker_runners=runners_for(waiter),
        clock=lambda: now,
    )

    state = await controller.start()
    assert state["session_started_at"] == now
    assert state["first_live_candle_open_time"] == datetime(
        2026, 12, 12, 10, 16, tzinfo=UTC
    )
    assert state["first_live_feature_time"] == datetime(
        2026, 12, 12, 10, 17, tzinfo=UTC
    )
    await controller.stop()


@pytest.mark.asyncio
async def test_start_after_stop_creates_a_new_session_boundary():
    waiter = asyncio.Event()

    async def load_boundaries():
        return None, None

    controller = MonitoringLifecycleController(
        boundary_loader=load_boundaries,
        worker_runners=runners_for(waiter),
    )
    first = await controller.start()
    await controller.stop()
    second = await controller.start()

    assert first["session_id"] != second["session_id"]
    assert second["session_started_at"] > first["session_started_at"]
    await controller.stop()

@pytest.mark.asyncio
async def test_transient_database_boundary_failure_is_retried_before_start():
    attempts = 0
    waiter = asyncio.Event()

    async def load_boundaries():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectionError("temporary database disconnect")
        return None, None

    controller = MonitoringLifecycleController(
        boundary_loader=load_boundaries,
        worker_runners=runners_for(waiter),
        boundary_retry_backoff_seconds=0,
    )

    state = await controller.start()

    assert state["state"] == "running"
    assert attempts == 2
    await controller.stop()


@pytest.mark.asyncio
async def test_non_transient_boundary_failure_is_not_retried():
    attempts = 0

    async def load_boundaries():
        nonlocal attempts
        attempts += 1
        raise ValueError("invalid database configuration")

    controller = MonitoringLifecycleController(
        boundary_loader=load_boundaries,
        boundary_retry_backoff_seconds=0,
    )

    with pytest.raises(ValueError, match="invalid database configuration"):
        await controller.start()

    assert attempts == 1
    assert controller.status()["state"] == "failed"


@pytest.mark.asyncio
async def test_simultaneous_start_requests_create_only_one_monitoring_session():
    boundary_entered = asyncio.Event()
    release_boundary = asyncio.Event()
    waiter = asyncio.Event()

    async def load_boundaries():
        boundary_entered.set()
        await release_boundary.wait()
        return None, None

    controller = MonitoringLifecycleController(
        boundary_loader=load_boundaries,
        worker_runners=runners_for(waiter),
        boundary_retry_backoff_seconds=0,
    )

    first = asyncio.create_task(controller.start())
    await boundary_entered.wait()
    second = asyncio.create_task(controller.start())
    release_boundary.set()

    first_result, second_result = await asyncio.gather(
        first, second, return_exceptions=True
    )

    assert first_result["state"] == "running"
    assert isinstance(second_result, MonitoringAlreadyRunning)
    assert len(controller._tasks) == len(WORKER_NAMES)
    await controller.stop()



async def test_independent_worker_failure_leaves_other_session_running():
    async def fail(session):
        raise RuntimeError("isolated failure")

    runners = runners_for(asyncio.Event())
    runners["feature_processing"] = fail
    controller = MonitoringLifecycleController(
        boundary_loader=_empty_boundaries, worker_runners=runners
    )
    try:
        await controller.start("kline_ingestion")
        await controller.start("feature_processing")
        await asyncio.sleep(0)
        status = controller.status()
        assert status["active_count"] == 1
        assert status["workers"]["kline_ingestion"]["status"] == "running"
        assert status["workers"]["feature_processing"]["status"] == "failed"
    finally:
        await controller.stop()


@pytest.mark.asyncio
async def test_immediate_failure_marks_unstarted_siblings_stopped():
    async def boundaries():
        return None, None

    async def fail(session):
        raise RuntimeError("startup failed")

    runners = runners_for(asyncio.Event())
    first, *siblings = WORKER_NAMES
    runners[first] = fail
    controller = MonitoringLifecycleController(
        boundary_loader=boundaries, worker_runners=runners
    )
    await controller.start()
    await asyncio.sleep(0)
    status = controller.status()
    assert status["state"] == "failed"
    assert status["active_count"] == 0
    for name in siblings:
        worker = status["workers"][name]
        assert worker["status"] == "stopped"
        assert worker["finished_at"] is not None
