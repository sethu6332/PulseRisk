from datetime import timedelta
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.detection.incidents import (
    AlertObservation,
    group_alerts_into_incidents,
)
from pulserisk.storage.database import get_session
from pulserisk.storage.models import (
    Candle,
    MarketAlertRecord,
    MarketFeatureRecord,
    ModelScoreRecord,
    RawTrade,
)

app = FastAPI(
    title="PulseRisk API",
    description="Real-time cryptocurrency market intelligence API.",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health(
    session: Annotated[AsyncSession, Depends(get_session)],
):
    await session.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected"}


@app.get("/api/markets/{symbol}/overview")
async def market_overview(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    symbol = symbol.upper()

    latest_candle = await session.scalar(
        select(Candle)
        .where(
            Candle.symbol == symbol,
            Candle.interval == "1m",
            Candle.is_finalized.is_(True),
        )
        .order_by(Candle.open_time.desc())
        .limit(1)
    )

    latest_feature = await session.scalar(
        select(MarketFeatureRecord)
        .where(MarketFeatureRecord.symbol == symbol)
        .order_by(MarketFeatureRecord.feature_time.desc())
        .limit(1)
    )

    latest_score = await session.scalar(
        select(ModelScoreRecord)
        .where(
            ModelScoreRecord.symbol == symbol,
            ModelScoreRecord.model_name == "online_iforest",
            ModelScoreRecord.model_version == "1.0",
        )
        .order_by(ModelScoreRecord.feature_time.desc())
        .limit(1)
    )

    latest_trade = await session.scalar(
        select(RawTrade)
        .where(RawTrade.symbol == symbol)
        .order_by(RawTrade.trade_time.desc(), RawTrade.id.desc())
        .limit(1)
    )

    open_alerts = await session.scalar(
        select(func.count())
        .select_from(MarketAlertRecord)
        .where(
            MarketAlertRecord.symbol == symbol,
            MarketAlertRecord.status == "open",
        )
    )

    return {
        "symbol": symbol,
        "latest_trade_time": (
            latest_trade.trade_time if latest_trade else None
        ),
        "latest_trade_price": (
            float(latest_trade.price) if latest_trade else None
        ),
        "latest_trade_quantity": (
            float(latest_trade.quantity) if latest_trade else None
        ),
        "latest_trade_side": (
            latest_trade.aggressor_side if latest_trade else None
        ),
        "latest_candle": (
            {
                "open_time": latest_candle.open_time,
                "open": float(latest_candle.open),
                "high": float(latest_candle.high),
                "low": float(latest_candle.low),
                "close": float(latest_candle.close),
                "volume": float(latest_candle.volume),
            }
            if latest_candle
            else None
        ),
        "features": (
            {
                "feature_time": latest_feature.feature_time,
                "return_1h": latest_feature.return_1h,
                "volatility_5m": latest_feature.volatility_5m,
                "relative_volume_1m": latest_feature.relative_volume_1m,
                "volume_imbalance_1m": (latest_feature.volume_imbalance_1m),
                "trade_count_ratio": latest_feature.trade_count_ratio,
            }
            if latest_feature
            else None
        ),
        "latest_score": (
            {
                "feature_time": latest_score.feature_time,
                "score": latest_score.score,
                "samples_seen": latest_score.samples_seen,
            }
            if latest_score
            else None
        ),
        "open_alert_count": open_alerts or 0,
    }


@app.get("/api/markets/{symbol}/candles")
async def market_candles(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    interval: Annotated[Literal["1m", "5m", "15m", "1h"], Query()] = "1m",
    limit: Annotated[int, Query(ge=1, le=20000)] = 180,
):
    symbol = symbol.upper()

    statement = (
        select(Candle)
        .where(
            Candle.symbol == symbol,
            Candle.interval == interval,
            Candle.is_finalized.is_(True),
        )
        .order_by(Candle.open_time.desc())
        .limit(limit)
    )

    rows = list((await session.scalars(statement)).all())
    rows.reverse()

    return {
        "symbol": symbol,
        "interval": interval,
        "candles": [
            {
                "open_time": row.open_time,
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
                "trade_count": row.trade_count,
            }
            for row in rows
        ],
    }


@app.get("/api/markets/{symbol}/scores")
async def market_scores(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=20000)] = 120,
):
    statement = (
        select(ModelScoreRecord)
        .where(
            ModelScoreRecord.symbol == symbol.upper(),
            ModelScoreRecord.model_name == "online_iforest",
            ModelScoreRecord.model_version == "1.0",
        )
        .order_by(ModelScoreRecord.feature_time.desc())
        .limit(limit)
    )

    rows = list((await session.scalars(statement)).all())
    rows.reverse()

    return {
        "symbol": symbol.upper(),
        "scores": [
            {
                "feature_time": row.feature_time,
                "score": row.score,
                "samples_seen": row.samples_seen,
            }
            for row in rows
        ],
    }


@app.get("/api/markets/{symbol}/alerts")
async def market_alerts(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    status: Annotated[
        Literal["open", "acknowledged", "resolved"] | None, Query()
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 30,
):
    statement = select(MarketAlertRecord).where(
        MarketAlertRecord.symbol == symbol.upper()
    )

    if status:
        statement = statement.where(MarketAlertRecord.status == status)

    statement = statement.order_by(MarketAlertRecord.created_at.desc()).limit(limit)

    rows = list((await session.scalars(statement)).all())

    return {
        "symbol": symbol.upper(),
        "alerts": [
            {
                "id": row.id,
                "feature_time": row.feature_time,
                "created_at": row.created_at,
                "calibrated_score": row.calibrated_score,
                "severity": row.severity,
                "status": row.status,
                "evidence": row.evidence,
            }
            for row in rows
        ],
    }


@app.get("/api/markets/{symbol}/incidents")
async def market_incidents(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=10000)] = 5000,
    max_gap_minutes: Annotated[int, Query(ge=0, le=60)] = 5,
):
    """Return dynamically grouped episodes from persisted market alerts."""
    symbol = symbol.upper()

    statement = (
        select(MarketAlertRecord)
        .where(MarketAlertRecord.symbol == symbol)
        .order_by(
            MarketAlertRecord.feature_time.desc(),
            MarketAlertRecord.id.desc(),
        )
        .limit(limit)
    )

    rows = list((await session.scalars(statement)).all())
    rows.reverse()

    observations = [
        AlertObservation(
            alert_id=row.id,
            symbol=row.symbol,
            feature_time=row.feature_time,
            calibrated_score=row.calibrated_score,
            severity=row.severity,
        )
        for row in rows
    ]

    episodes = group_alerts_into_incidents(
        observations,
        max_gap=timedelta(minutes=max_gap_minutes),
    )

    return {
        "symbol": symbol,
        "alert_count": len(observations),
        "incident_count": len(episodes),
        "max_gap_minutes": max_gap_minutes,
        "truncated": len(rows) == limit,
        "incidents": [
            {
                "symbol": episode.symbol,
                "start_time": episode.start_time,
                "end_time": episode.end_time,
                "peak_alert_id": episode.peak_alert_id,
                "peak_calibrated_score": episode.peak_calibrated_score,
                "severity": episode.severity,
                "alert_count": episode.alert_count,
                "alert_ids": list(episode.alert_ids),
            }
            for episode in episodes
        ],
    }
