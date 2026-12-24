"""Read-only evidence shared by the dashboard and LangGraph tools."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.storage.database import get_session
from pulserisk.storage.models import DirectionForecast
from pulserisk.storage.models import TrendMinute as T
from pulserisk.trends.direction import NAMES
from pulserisk.trends.engine import LABELS, MINUTE
from pulserisk.trends.service import finalized

router = APIRouter(prefix="/api/markets/{symbol}/trends", tags=["Trend intelligence"])
DB = Annotated[AsyncSession, Depends(get_session)]
Limit = Annotated[int, Query(ge=1, le=500)]


def history(symbol):
    if symbol.upper() != "BTCUSDT":
        raise HTTPException(404, "Only BTCUSDT is supported")
    return select(T).where(T.symbol == symbol.upper()).order_by(T.as_of.desc())


def prediction(row):
    if row.p5 is None:
        return None
    median = "≤5 min" if row.p5 <= 0.5 else "5–15 min" if row.p15 <= 0.5 else ">15 min"
    return dict(
        as_of=row.as_of,
        created_at=row.created_at,
        version=row.version,
        replay=row.replay,
        median_range=median,
        horizons=[
            dict(
                minutes=h,
                continuation=p,
                ending=1 - p,
                survived=y,
                brier=(p - int(y)) ** 2 if y is not None else None,
            )
            for h, p, y in [(5, row.p5, row.survived5), (15, row.p15, row.survived15)]
        ],
    )


@router.get("/current")
async def current(symbol: str, session: DB):
    rows = (await session.scalars(history(symbol).limit(2))).all()
    now = datetime.now(UTC)
    latest = await session.scalar(finalized(symbol.upper(), now).limit(1))
    if not latest:
        return dict(status="no_data")
    at = latest.open_time + MINUTE
    if not rows or rows[0].as_of != at or not rows[0].ready:
        return dict(status="warming_up", as_of=at)
    r = rows[0]
    delta = None
    if r.side and len(rows) == 2 and rows[1].started_at == r.started_at:
        delta = r.side * (r.z - rows[1].z)
    status = "stale" if now - at >= 2 * MINUTE else "ready"
    return dict(
        status=status,
        as_of=at,
        regime=LABELS[r.side],
        started_at=r.started_at,
        elapsed_minutes=(at - r.started_at) // MINUTE,
        z=r.z,
        strength=r.side * r.z,
        strength_change=delta,
        prediction=prediction(r) if status == "ready" else None,
    )


@router.get("/episodes")
async def episodes(symbol: str, session: DB, limit: Limit = 50):
    rows = (
        await session.scalars(
            history(symbol)
            .where(T.ended.is_(True), T.ready.is_(True), T.side != 0)
            .limit(limit)
        )
    ).all()
    return {
        "episodes": [
            dict(
                regime=LABELS[r.side],
                started_at=r.started_at,
                ended_at=r.as_of + MINUTE,
                duration_minutes=(r.as_of - r.started_at) // MINUTE + 1,
            )
            for r in rows
        ]
    }


@router.get("/predictions")
async def predictions(
    symbol: str, session: DB, limit: Limit = 100, before: datetime | None = None
):
    query = history(symbol).where(T.p5.is_not(None))
    if before:
        if before.tzinfo is None:
            raise HTTPException(422, "Specify a timezone")
        query = query.where(T.as_of < before)
    rows = (await session.scalars(query.limit(limit))).all()
    return {
        "predictions": [
            dict(**prediction(r), regime=LABELS[r.side], started_at=r.started_at)
            for r in rows
        ]
    }


@router.get("/timeline")
async def timeline(symbol: str, session: DB, limit: Limit = 180):
    rows = (
        await session.scalars(history(symbol).where(T.ready.is_(True)).limit(limit))
    ).all()
    return {
        "minutes": [dict(as_of=r.as_of, regime=LABELS[r.side]) for r in reversed(rows)]
    }


def direction_result(row):
    horizons = []
    for h in (5, 15):
        p = getattr(row, f"probabilities{h}")
        actual = getattr(row, f"actual{h}")
        horizons.append(
            dict(
                minutes=h,
                target_time=row.as_of + h * MINUTE,
                probabilities=dict(zip(NAMES, p, strict=True)),
                predicted=NAMES[p.index(max(p))],
                actual=NAMES[actual] if actual is not None else None,
            )
        )
    return dict(
        as_of=row.as_of,
        created_at=row.created_at,
        version=row.version,
        replay=row.replay,
        current=NAMES[row.current_state],
        horizons=horizons,
    )


def direction_performance(rows):
    result = []
    for h in (5, 15):
        eligible = [r for r in rows if getattr(r, f"actual{h}") is not None][:100]
        correct = changes = hits = 0
        for row in eligible:
            probs = getattr(row, f"probabilities{h}")
            actual = getattr(row, f"actual{h}")
            right = probs.index(max(probs)) == actual
            correct += right
            if actual != row.current_state:
                changes += 1
                hits += right
        result.append(
            dict(
                minutes=h,
                count=len(eligible),
                correct=correct,
                changes=changes,
                correct_changes=hits,
                oldest=eligible[-1].as_of if eligible else None,
                newest=eligible[0].as_of if eligible else None,
            )
        )
    return result


@router.get("/direction")
async def direction(symbol: str, session: DB, limit: Limit = 6):
    """Only match a forecast to the exact most recent closed minute."""
    state = await current(symbol, session)
    query = (
        select(DirectionForecast)
        .where(DirectionForecast.symbol == symbol.upper())
        .order_by(DirectionForecast.as_of.desc())
    )
    rows = (await session.scalars(query.limit(max(120, limit + 15)))).all()
    latest = rows[0] if rows else None
    status = state["status"]
    if status == "ready" and (not latest or latest.as_of != state["as_of"]):
        status = "unavailable"
    version = latest.version if latest else None
    history = [
        direction_result(r)
        for r in rows
        if r.actual5 is not None or r.actual15 is not None
    ][:limit]
    # Do not mix replay decisions, older models, or unevaluated calls with live results.
    live = (
        (
            await session.scalars(
                query.where(
                    DirectionForecast.version == version,
                    DirectionForecast.replay.is_(False),
                    DirectionForecast.actual5.is_not(None),
                ).limit(115)
            )
        ).all()
        if latest
        else []
    )
    return dict(
        status=status,
        forecast=direction_result(latest) if status == "ready" else None,
        history=history,
        version=version,
        live=direction_performance(live),
        replay=direction_performance(
            [r for r in rows if r.replay and r.version == version]
        ),
    )
