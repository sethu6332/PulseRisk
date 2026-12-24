"""Incremental, transactional trend processing. Never writes candles or anomaly rows."""

import logging
from datetime import UTC, datetime

from sqlalchemy import select, text

from pulserisk.storage.models import Candle, TrendMinute
from pulserisk.trends.engine import MINUTE, replay_candles
from pulserisk.trends.model import load_model

logger = logging.getLogger(__name__)


def finalized(symbol, now):
    return (
        select(Candle)
        .where(
            Candle.symbol == symbol,
            Candle.exchange == "binance",
            Candle.market_type == "spot",
            Candle.interval == "1m",
            Candle.is_finalized.is_(True),
            Candle.open_time <= now - MINUTE,
            Candle.close_time <= now,
        )
        .order_by(Candle.open_time.desc())
    )


async def process_trends(session, symbol, live_from, now=None):
    if symbol != "BTCUSDT":
        return 0
    now = now or datetime.now(UTC)
    # Serialize concurrent worker starts without blocking other feature writes.
    if not await session.scalar(text("SELECT pg_try_advisory_xact_lock(72494901)")):
        return 0
    previous = list(
        reversed(
            (
                await session.scalars(
                    select(TrendMinute)
                    .where(TrendMinute.symbol == symbol)
                    .order_by(TrendMinute.as_of.desc())
                    .limit(60)
                )
            ).all()
        )
    )
    stmt = finalized(symbol, now)
    if previous:
        stmt = stmt.where(Candle.open_time >= previous[-1].as_of - 60 * MINUTE)
    candles = list(reversed((await session.scalars(stmt.limit(780))).all()))
    try:
        model = load_model()
    except (OSError, ValueError):
        logger.exception("Trend model unavailable. Recording direction only.")
        model = None
    rows = replay_candles(candles, previous, model, live_from, now)
    session.add_all(rows)
    # A failed endpoint forecast must never discard existing hazard checkpoints.
    from pulserisk.trends.direction_service import sync_direction

    try:
        async with session.begin_nested():
            await sync_direction(session, symbol, now, live_from)
    except Exception:
        logger.exception("Direction sync failed. Retrying on the next worker pass.")
    return len(rows)
