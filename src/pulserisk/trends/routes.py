"""Read-only evidence shared by the dashboard and LangGraph tools."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.storage.database import get_session
from pulserisk.storage.models import TrendMinute as T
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
