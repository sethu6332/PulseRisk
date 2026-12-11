from datetime import timedelta
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.incidents import AlertObservation, group_alerts_into_incidents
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

    latest_price_candle = await session.scalar(
        select(Candle)
        .where(
            Candle.exchange == "binance",
            Candle.market_type == "spot",
            Candle.symbol == symbol,
            Candle.interval == "1m",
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

    # Raw trades remain a compatibility fallback; Kline candles are primary.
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

    if latest_price_candle is not None:
        latest_price = float(latest_price_candle.close)
        latest_price_time = (
            latest_price_candle.close_time
            if latest_price_candle.is_finalized
            else latest_price_candle.open_time
        )
        latest_price_source = "kline"
        latest_price_quantity = None
        latest_price_side = None
    elif latest_trade is not None:
        latest_price = float(latest_trade.price)
        latest_price_time = latest_trade.trade_time
        latest_price_source = "raw_trade"
        latest_price_quantity = float(latest_trade.quantity)
        latest_price_side = latest_trade.aggressor_side
    else:
        latest_price = None
        latest_price_time = None
        latest_price_source = None
        latest_price_quantity = None
        latest_price_side = None

    return {
        "symbol": symbol,
        "latest_trade_time": latest_price_time,
        "latest_trade_price": latest_price,
        "latest_trade_quantity": latest_price_quantity,
        "latest_trade_side": latest_price_side,
        "latest_price_source": latest_price_source,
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
                "volume_imbalance_1m": latest_feature.volume_imbalance_1m,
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
        "count": len(rows),
        "candles": [
            {
                "open_time": row.open_time,
                "close_time": row.close_time,
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
                "quote_volume": float(row.quote_volume),
                "buy_volume": float(row.buy_volume),
                "sell_volume": float(row.sell_volume),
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
    symbol = symbol.upper()

    statement = (
        select(ModelScoreRecord)
        .where(ModelScoreRecord.symbol == symbol)
        .order_by(ModelScoreRecord.feature_time.desc())
        .limit(limit)
    )

    rows = list((await session.scalars(statement)).all())
    rows.reverse()

    return {
        "symbol": symbol,
        "count": len(rows),
        "scores": [
            {
                "feature_time": row.feature_time,
                "score": row.score,
                "samples_seen": row.samples_seen,
                "model_name": row.model_name,
                "model_version": row.model_version,
            }
            for row in rows
        ],
    }


@app.get("/api/markets/{symbol}/alerts")
async def market_alerts(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    status: Annotated[
        Literal["open", "acknowledged", "resolved"] | None,
        Query(),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
):
    symbol = symbol.upper()

    statement = select(MarketAlertRecord).where(
        MarketAlertRecord.symbol == symbol
    )

    if status:
        statement = statement.where(MarketAlertRecord.status == status)

    statement = (
        statement
        .order_by(
            MarketAlertRecord.feature_time.desc(),
            MarketAlertRecord.id.desc(),
        )
        .limit(limit)
    )

    rows = list((await session.scalars(statement)).all())
    rows.reverse()

    return {
        "symbol": symbol,
        "count": len(rows),
        "alerts": [
            {
                "id": row.id,
                "feature_time": row.feature_time,
                "created_at": row.created_at,
                "calibrated_score": row.calibrated_score,
                "alert_threshold": row.alert_threshold,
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
    max_gap_minutes: Annotated[int, Query(ge=1, le=120)] = 5,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
):
    """Group persisted alerts into chronological incident episodes."""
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


@app.get("/api/markets/{symbol}/alerts/{alert_id}/context")
async def market_alert_context(
    symbol: str,
    alert_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    window_minutes: Annotated[int, Query(ge=1, le=120)] = 30,
):
    """Return read-only market evidence surrounding one persisted alert."""
    symbol = symbol.upper()

    alert = await session.scalar(
        select(MarketAlertRecord).where(
            MarketAlertRecord.id == alert_id,
            MarketAlertRecord.symbol == symbol,
        )
    )

    if alert is None:
        raise HTTPException(
            status_code=404,
            detail="Alert not found.",
        )

    window_start = alert.feature_time - timedelta(minutes=window_minutes)
    window_end = alert.feature_time + timedelta(minutes=window_minutes)

    linked_score = await session.scalar(
        select(ModelScoreRecord).where(
            ModelScoreRecord.id == alert.model_score_id,
            ModelScoreRecord.symbol == symbol,
        )
    )

    # Feature timestamps correspond to candle open_time + one minute.
    candle_start = window_start - timedelta(minutes=1)
    candle_end = window_end - timedelta(minutes=1)

    candle_statement = (
        select(Candle)
        .where(
            Candle.symbol == symbol,
            Candle.interval == "1m",
            Candle.is_finalized.is_(True),
            Candle.open_time >= candle_start,
            Candle.open_time <= candle_end,
        )
        .order_by(Candle.open_time.asc())
    )

    candle_rows = list((await session.scalars(candle_statement)).all())

    score_rows = []

    if linked_score is not None:
        score_statement = (
            select(ModelScoreRecord)
            .where(
                ModelScoreRecord.symbol == symbol,
                ModelScoreRecord.model_name == linked_score.model_name,
                ModelScoreRecord.model_version == linked_score.model_version,
                ModelScoreRecord.feature_time >= window_start,
                ModelScoreRecord.feature_time <= window_end,
            )
            .order_by(ModelScoreRecord.feature_time.asc())
        )

        score_rows = list((await session.scalars(score_statement)).all())

    return {
        "symbol": symbol,
        "window": {
            "start_time": window_start,
            "end_time": window_end,
            "minutes_before_after": window_minutes,
        },
        "alert": {
            "id": alert.id,
            "feature_time": alert.feature_time,
            "created_at": alert.created_at,
            "calibrated_score": alert.calibrated_score,
            "alert_threshold": alert.alert_threshold,
            "severity": alert.severity,
            "status": alert.status,
            "evidence": alert.evidence,
        },
        "linked_model_score": (
            {
                "score": linked_score.score,
                "samples_seen": linked_score.samples_seen,
                "model_name": linked_score.model_name,
                "model_version": linked_score.model_version,
                "feature_version": linked_score.feature_version,
                "feature_snapshot": linked_score.feature_snapshot,
                "model_parameters": linked_score.model_parameters,
            }
            if linked_score is not None
            else None
        ),
        "candles": [
            {
                "open_time": row.open_time,
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
                "quote_volume": float(row.quote_volume),
                "buy_volume": float(row.buy_volume),
                "sell_volume": float(row.sell_volume),
                "trade_count": row.trade_count,
            }
            for row in candle_rows
        ],
        "scores": [
            {
                "feature_time": row.feature_time,
                "score": row.score,
                "samples_seen": row.samples_seen,
            }
            for row in score_rows
        ],
    }
