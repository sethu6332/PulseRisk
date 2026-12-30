"""Read-only evidence for one turn. Runtime objects and exception text stay private."""

import math
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from pulserisk.detection.online_iforest import FEATURE_NAMES
from pulserisk.storage.models import (
    Candle,
    DirectionForecast,
    MarketAlertRecord,
    MarketFeatureRecord,
    ModelScoreRecord,
    TrendMinute,
)
from pulserisk.trends.engine import MINUTE
from pulserisk.trends.service import finalized

WORKERS = {
    "kline_ingestion": "Kline ingestion",
    "feature_processing": "Feature processing",
    "anomaly_detection": "Anomaly detection",
    "live_price_ticker": "Live price ticker",
}
FRESH = timedelta(seconds=90)
TOOLS = {
    "kline_ingestion": "get_ingestion_health",
    "feature_processing": "get_feature_health",
    "anomaly_detection": "get_detector_health",
    "no_alerts": "get_detector_health",
    "forecasting": "get_forecasting_health",
    "pipeline": "get_pipeline_health",
    "status": "get_system_health",
    "live_price_ticker": "get_system_health",
    "stopped_workers": "get_system_health",
    "count": "get_candle_count",
}
HEALTH_TOOLS = frozenset(TOOLS.values())


def stamp(t):
    return t.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def result(status, text, **evidence):
    return dict(status=status, lines=[text], **evidence)


def worker_state(worker, at, now, first=None):
    status = worker["status"]
    if status in ("stopped", "stopping"):
        return "stopped"
    if status == "starting":
        return "warming_up"
    if status != "running":
        return "degraded"
    if first and first > now:
        return "warming_up"
    if not at:
        return "unavailable"
    if now - at > FRESH:
        return "stale"
    if (first and at < first) or (
        worker.get("started_at") and at <= worker["started_at"]
    ):
        return "warming_up"
    return "healthy"


def ingestion(state, candle, now):
    worker = state["workers"]["kline_ingestion"]
    start = state.get("first_live_candle_open_time")
    first = start + MINUTE if start else None
    status = worker_state(worker, candle, now, first)
    if status == "healthy":
        text = (
            "Yes, kline ingestion is running. "
            f"Latest {state['symbol']} candle closed at {stamp(candle)}."
        )
    elif status == "warming_up":
        text = "Kline ingestion is starting."
        if first and first > now:
            text += f" First live close due at {stamp(first)}."
    elif status == "stale":
        text = (
            "Kline ingestion is running, but data is stale. "
            f"Last close at {stamp(candle)}."
        )
    elif status == "unavailable":
        text = "Kline ingestion is running, but no closed candle is stored yet."
    else:
        text = (
            "Kline ingestion failed."
            if status == "degraded"
            else "Kline ingestion is stopped."
        )
    return result(
        status,
        text,
        worker=worker["status"],
        close=candle,
        heartbeat=worker.get("last_heartbeat"),
    )


def feature_values(row):
    values = {}
    issues = {}
    for key in FEATURE_NAMES:
        value = getattr(row, key, None)
        if value is None or not math.isfinite(value):
            issues[key] = "missing or non-finite"
            value = None
        elif (
            (key.startswith("volatility_") and value < 0)
            or (key in ("relative_volume_1m", "trade_count_ratio") and value < 0)
            or (key == "volume_imbalance_1m" and abs(value) > 1)
            or (key == "return_1h" and value <= -1)
        ):
            issues[key] = "outside expected range"
        values[key] = value
    return values, issues


def feature_health(state, rows, candle, consecutive, now, view=None):
    worker = state["workers"]["feature_processing"]
    first = state.get("first_live_feature_time")
    at = rows[0].feature_time if rows else None
    status = worker_state(worker, at, now, first)
    values, issues = feature_values(rows[0] if rows else None)
    lag = int((candle - at).total_seconds()) if candle and at else None
    recent = [
        r
        for r in rows
        if (not first or r.feature_time >= first)
        and (not worker.get("started_at") or r.feature_time > worker["started_at"])
    ]
    gaps = sum(
        a.feature_time - b.feature_time != MINUTE
        for a, b in zip(recent, recent[1:], strict=False)
    )
    evidence = dict(
        worker=worker["status"],
        feature_time=at,
        close=candle,
        lag_seconds=lag,
        consecutive_candles=consecutive,
        values=values,
        issues=issues,
        recent_rows=len(recent),
        gaps=gaps,
        first_eligible=first,
    )
    if status == "stopped":
        text = "Feature processing is stopped."
    elif status == "degraded":
        text = "Feature processing failed."
    elif state["workers"]["kline_ingestion"]["status"] != "running":
        status, text = (
            "degraded",
            "Feature processing is running, but kline ingestion is not running.",
        )
    elif status == "warming_up":
        text = "Feature processing is warming up."
        if first and first > now:
            text += f" First update due at {stamp(first)}."
    elif not candle:
        status, text = (
            "unavailable",
            "No finalized candle is available to verify features.",
        )
    elif now - candle > FRESH or status == "stale":
        status, text = "stale", f"Data is stale. Last closed candle at {stamp(candle)}."
    elif consecutive < 61:
        status = "warming_up" if not rows else "degraded"
        text = f"Only {consecutive}/61 closed minutes. Check for gaps."
    elif not rows:
        text = "Feature processing is running, but no feature update is stored yet."
    elif issues:
        status = "degraded"
        text = (
            f"Only {len(values) - len(issues)}/8 values are valid. "
            f"Invalid fields: {', '.join(issues)}."
        )
    elif lag:
        status = "degraded"
        text = f"Last closed candle at {stamp(candle)}."
    elif gaps:
        status = "degraded"
        text = f"Found {gaps} gaps in the last {len(recent)} feature rows."
    else:
        text = f"Yes, all 8 features updated at {stamp(at)}."
        if len(recent) > 1 and recent[1].feature_version == recent[0].feature_version:
            prior, bad = feature_values(recent[1])
            if not bad:
                changed = sum(values[k] != prior[k] for k in FEATURE_NAMES)
                text += f" {changed}/8 values changed since the previous minute."
        if view == "delay":
            text = f"All eight match the {stamp(at)} close. No delay."
        if view == "why":
            text = (
                f"All eight are stored together at {stamp(at)}. "
                "Their timestamp matches the latest finalized candle."
            )
        if view == "time":
            text = f"Latest feature minute ended at {stamp(at)}."
            created = getattr(rows[0], "created_at", None)
            if created:
                text += f" Stored at {stamp(created)}."
    if at and status != "healthy":
        text += f" Latest feature row at {stamp(at)}."
    if lag and status not in ("stopped", "warming_up"):
        direction = "behind" if lag > 0 else "ahead of"
        text += f" All eight are out of sync by {abs(lag)} seconds ({direction})."
    if rows and view == "resolve":
        if len(issues) == 1:
            view = next(iter(issues))
        else:
            text = "Which feature do you mean? All eight share the same timestamp."
    if rows and (view in FEATURE_NAMES or view == "values"):
        keys = [view] if view in FEATURE_NAMES else FEATURE_NAMES
        detail = ", ".join(
            f"{k} " + (issues[k] if k in issues else f"{values[k]:.6g}") for k in keys
        )
        text = (f"At {stamp(at)}" if status == "healthy" else text) + f" · {detail}"
    return result(status, text, **evidence)


def recent(model, symbol, now):
    return (
        select(model)
        .where(
            model.exchange == "binance",
            model.market_type == "spot",
            model.symbol == symbol,
            model.feature_time <= now,
        )
        .order_by(model.feature_time.desc(), model.id.desc())
    )


async def detector(session, state, at, now, alerts):
    symbol = state["symbol"]
    worker = state["workers"]["anomaly_detection"]
    score = await session.scalar(recent(ModelScoreRecord, symbol, now).limit(1))
    t = score.feature_time if score else None
    status = worker_state(worker, t, now, state.get("first_live_feature_time"))
    if status == "healthy" and (
        at != t
        or not math.isfinite(score.score)
        or state["workers"]["feature_processing"]["status"] != "running"
    ):
        status = "degraded"
    text = f"Anomaly detection is {status.replace('_', ' ')}."
    if t and math.isfinite(score.score):
        text += f" Latest score {score.score:.5g} at {stamp(t)}."
    elif status == "unavailable":
        text += " No stored score. Detector warm-up requires 60 observations."
    details = dict(worker=worker["status"], score_time=t)
    if alerts:
        count = await session.scalar(
            select(func.count())
            .select_from(MarketAlertRecord)
            .where(
                MarketAlertRecord.symbol == symbol,
                MarketAlertRecord.feature_time > now - timedelta(hours=24),
                MarketAlertRecord.feature_time <= now,
            )
        )
        details["alerts_24h"] = count
        text += f" {count} stored alerts in the last 24 hours."
        if not count:
            text += (
                " Alerts need 200 prior scores and a calibrated rank of at least "
                "0.990. The exact cause is unconfirmed."
            )
    return result(status, text, **details)


async def forecasting(session, state, candle, now):
    symbol = state["symbol"]

    async def last(model):
        return await session.scalar(
            select(model)
            .where(model.symbol == symbol, model.as_of <= now)
            .order_by(model.as_of.desc())
            .limit(1)
        )

    trend = await last(TrendMinute)
    forecast = await last(DirectionForecast)
    t = forecast.as_of if forecast else None
    status = worker_state(
        state["workers"]["feature_processing"],
        t,
        now,
        state.get("first_live_feature_time"),
    )
    if status not in ("stopped", "warming_up", "degraded"):
        if not candle or not trend:
            status = "unavailable"
        elif now - candle > FRESH:
            status = "stale"
        elif not trend.ready:
            status = "warming_up"
        elif (
            state["workers"]["kline_ingestion"]["status"] != "running"
            or trend.as_of != candle
            or t != candle
            or forecast.replay
            or not all(
                len(probs) == 3
                and all(math.isfinite(p) and 0 <= p <= 1 for p in probs)
                and math.isclose(sum(probs), 1.0, abs_tol=1e-6)
                for probs in (forecast.probabilities5, forecast.probabilities15)
            )
            or (trend.side and (trend.p5 is None or trend.p15 is None or trend.replay))
        ):
            status = "degraded"
    text = f"Forecasting is {status.replace('_', ' ')}."
    if t:
        kind = "replay" if forecast.replay else "direction forecast"
        text += f" Latest {kind} at {stamp(t)}."
    if trend and trend.ready and not trend.side:
        text += " Sideways periods have no continuation estimate."
    return result(
        status,
        text,
        close=candle,
        decision=t,
        trend_time=trend.as_of if trend else None,
    )


async def read_health(session, controller, intent, now=None):
    now = now or datetime.now(UTC)
    tool = intent.market_tool
    symbol = intent.symbol
    stmt = finalized(symbol, now)
    if tool == "get_candle_count":
        if intent.start_time:
            stmt = stmt.where(Candle.open_time >= intent.start_time)
        if intent.end_time:
            stmt = stmt.where(Candle.open_time < intent.end_time)
        n = await session.scalar(
            select(func.count()).select_from(stmt.order_by(None).subquery())
        )
        return result(
            "healthy",
            f"{n:,} finalized {symbol} one-minute candles stored as of {stamp(now)}.",
            count=n,
        )
    if not controller:
        return result(
            "unavailable", "Worker status is unavailable in this API process."
        )
    state = controller.status()
    if state["symbol"] != symbol:
        return result(
            "unavailable",
            f"No worker status for {symbol}. This process monitors {state['symbol']}.",
        )
    workers = state["workers"]
    if tool == "get_system_health" and intent.query == "stopped_workers":
        stopped = [WORKERS[k] for k, v in workers.items() if v["status"] == "stopped"]
        return result(
            "stopped" if stopped else "healthy",
            "Stopped workers: " + ", ".join(stopped)
            if stopped
            else "No workers are stopped.",
            workers={k: v["status"] for k, v in workers.items()},
        )
    if tool == "get_system_health":
        tick = controller.price_cache.get_fresh(symbol, now=now)
        worker = workers["live_price_ticker"]
        status = worker_state(worker, tick.event_time if tick else None, now)
        if not tick and worker["status"] == "running":
            status = "stale"
        ticker = result(
            status,
            f"Live price ticker is {worker['status']}. "
            + (
                f"{tick.price} USDT at {stamp(tick.event_time)}."
                if tick
                else "No fresh quote within 5 seconds."
            ),
        )
        if intent.query == "live_price_ticker":
            return ticker
    if tool == "get_ingestion_health":
        row = await session.scalar(stmt.limit(1))
        return ingestion(state, row.open_time + MINUTE if row else None, now)
    candles = (await session.scalars(stmt.limit(61))).all()
    candle = candles[0].open_time + MINUTE if candles else None
    if tool == "get_forecasting_health":
        return await forecasting(session, state, candle, now)
    consecutive = 0
    for row in candles:
        if row.open_time + MINUTE != candle - consecutive * MINUTE:
            break
        consecutive += 1
    rows = (
        await session.scalars(recent(MarketFeatureRecord, symbol, now).limit(6))
    ).all()
    at = rows[0].feature_time if rows else None
    if tool == "get_detector_health":
        return await detector(session, state, at, now, intent.query == "no_alerts")
    features = feature_health(state, rows, candle, consecutive, now, intent.query)
    if tool == "get_feature_health":
        return features
    checks = {
        "ingestion": ingestion(state, candle, now),
        "features": features,
        "detector": await detector(session, state, at, now, False),
        "forecasting": await forecasting(session, state, candle, now),
    }
    if tool == "get_system_health":
        checks["ticker"] = ticker
    failed = [v["lines"][0] for v in checks.values() if v["status"] != "healthy"]
    if tool == "get_pipeline_health" and intent.query == "models":
        return result(
            "degraded" if failed else "healthy",
            " ".join(checks[k]["lines"][0] for k in ("detector", "forecasting")),
            checked_at=now,
            components={k: v["status"] for k, v in checks.items()},
        )
    return result(
        "degraded" if failed else "healthy",
        " ".join(failed)
        if failed
        else f"All checks passed. Latest finalized candle at {stamp(candle)}.",
        checked_at=now,
        components={k: v["status"] for k, v in checks.items()},
    )
