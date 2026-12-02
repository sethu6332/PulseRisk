import asyncio
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from pulserisk.config import get_database_url
from pulserisk.storage.models import (
    Candle,
    MarketAlertRecord,
    MarketFeatureRecord,
    ModelScoreRecord,
    RawTrade,
)


async def _load_dashboard_data(
    symbol: str,
    candle_limit: int = 180,
    score_limit: int = 120,
) -> dict[str, Any]:
    """Read dashboard data using a short-lived async database engine."""

    engine = create_async_engine(
        get_database_url(),
        poolclass=NullPool,
        pool_pre_ping=True,
    )

    try:
        session_factory = async_sessionmaker(
            engine,
            expire_on_commit=False,
        )

        async with session_factory() as session:
            candle_statement = (
                select(
                    Candle.open_time,
                    Candle.open,
                    Candle.high,
                    Candle.low,
                    Candle.close,
                    Candle.volume,
                    Candle.quote_volume,
                    Candle.trade_count,
                )
                .where(
                    Candle.exchange == "binance",
                    Candle.market_type == "spot",
                    Candle.symbol == symbol,
                    Candle.interval == "1m",
                    Candle.is_finalized.is_(True),
                )
                .order_by(Candle.open_time.desc())
                .limit(candle_limit)
            )

            candle_rows = list(
                (await session.execute(candle_statement)).all()
            )

            candles = [
                {
                    "open_time": row.open_time,
                    "open": float(row.open),
                    "high": float(row.high),
                    "low": float(row.low),
                    "close": float(row.close),
                    "volume": float(row.volume),
                    "quote_volume": float(row.quote_volume),
                    "trade_count": row.trade_count,
                }
                for row in reversed(candle_rows)
            ]

            feature_statement = (
                select(MarketFeatureRecord)
                .where(
                    MarketFeatureRecord.exchange == "binance",
                    MarketFeatureRecord.market_type == "spot",
                    MarketFeatureRecord.symbol == symbol,
                )
                .order_by(MarketFeatureRecord.feature_time.desc())
                .limit(1)
            )

            feature = await session.scalar(feature_statement)

            feature_data = None

            if feature is not None:
                feature_data = {
                    "feature_time": feature.feature_time,
                    "return_1h": float(feature.return_1h),
                    "relative_volume_1m": float(
                        feature.relative_volume_1m
                    ),
                    "volume_imbalance_1m": float(
                        feature.volume_imbalance_1m
                    ),
                    "volatility_5m": float(feature.volatility_5m),
                    "volatility_15m": float(feature.volatility_15m),
                    "volatility_1h": float(feature.volatility_1h),
                    "trade_count_ratio": float(
                        feature.trade_count_ratio
                    ),
                }

            score_statement = (
                select(
                    ModelScoreRecord.feature_time,
                    ModelScoreRecord.score,
                    ModelScoreRecord.samples_seen,
                )
                .where(
                    ModelScoreRecord.exchange == "binance",
                    ModelScoreRecord.market_type == "spot",
                    ModelScoreRecord.symbol == symbol,
                    ModelScoreRecord.model_name == "online_iforest",
                    ModelScoreRecord.model_version == "1.0",
                )
                .order_by(ModelScoreRecord.feature_time.desc())
                .limit(score_limit)
            )

            score_rows = list(
                (await session.execute(score_statement)).all()
            )

            scores = [
                {
                    "feature_time": row.feature_time,
                    "score": float(row.score),
                    "samples_seen": row.samples_seen,
                }
                for row in reversed(score_rows)
            ]

            alert_statement = (
                select(MarketAlertRecord)
                .where(MarketAlertRecord.symbol == symbol)
                .order_by(MarketAlertRecord.created_at.desc())
                .limit(30)
            )

            alert_records = list(
                (await session.scalars(alert_statement)).all()
            )

            alerts = [
                {
                    "id": row.id,
                    "symbol": row.symbol,
                    "feature_time": row.feature_time,
                    "created_at": row.created_at,
                    "calibrated_score": float(row.calibrated_score),
                    "severity": row.severity,
                    "status": row.status,
                    "evidence": row.evidence,
                }
                for row in alert_records
            ]

            open_alert_count = await session.scalar(
                select(func.count())
                .select_from(MarketAlertRecord)
                .where(
                    MarketAlertRecord.symbol == symbol,
                    MarketAlertRecord.status == "open",
                )
            )

            latest_trade_time = await session.scalar(
                select(func.max(RawTrade.trade_time)).where(
                    RawTrade.exchange == "binance",
                    RawTrade.market_type == "spot",
                    RawTrade.symbol == symbol,
                )
            )

            return {
                "symbol": symbol,
                "candles": candles,
                "features": feature_data,
                "scores": scores,
                "alerts": alerts,
                "open_alert_count": open_alert_count or 0,
                "latest_trade_time": latest_trade_time,
            }

    finally:
        await engine.dispose()


def load_dashboard_data(
    symbol: str,
    candle_limit: int = 180,
    score_limit: int = 120,
) -> dict[str, Any]:
    """Synchronous entry point for the Streamlit application."""

    return asyncio.run(
        _load_dashboard_data(
            symbol=symbol,
            candle_limit=candle_limit,
            score_limit=score_limit,
        )
    )
