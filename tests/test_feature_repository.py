from datetime import UTC, datetime, timedelta

import pytest

from pulserisk.features.market_features import MarketFeatures
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.feature_repository import (
    get_feature,
    get_recent_features,
    upsert_feature,
    upsert_features,
)


def make_features(minute=0, return_value=0.01):
    return MarketFeatures(
        symbol="PULSEFEATUREUSDT",
        feature_time=datetime(
            2026, 1, 1, tzinfo=UTC
        ) + timedelta(minutes=minute),
        log_return_1m=return_value,
        volatility_5m=0.002,
        volatility_15m=0.003,
        volatility_1h=0.004,
        return_1h=0.02,
        relative_volume_1m=2.5,
        volume_imbalance_1m=0.3,
        trade_count_ratio=1.5,
    )


@pytest.mark.asyncio
async def test_insert_and_retrieve_feature():
    async with SessionFactory() as session:
        try:
            features = make_features()

            assert await upsert_feature(session, features)

            result = await get_feature(
                session,
                "PULSEFEATUREUSDT",
                features.feature_time,
            )

            assert result is not None
            assert result.log_return_1m == 0.01

        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_upsert_updates_existing_feature():
    async with SessionFactory() as session:
        try:
            features = make_features()

            await upsert_feature(session, features)

            updated = make_features(return_value=0.05)

            assert await upsert_feature(session, updated)

            result = await get_feature(
                session,
                "PULSEFEATUREUSDT",
                features.feature_time,
            )

            assert result.log_return_1m == 0.05

        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_batch_feature_insertion():
    async with SessionFactory() as session:
        try:
            features = [
                make_features(minute=0),
                make_features(minute=1),
            ]

            inserted = await upsert_features(session, features)

            assert inserted == 2

        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_empty_batch_returns_zero():
    async with SessionFactory() as session:
        assert await upsert_features(session, []) == 0


@pytest.mark.asyncio
async def test_duplicate_batch_keys_are_rejected():
    async with SessionFactory() as session:
        features = [make_features(), make_features()]

        with pytest.raises(ValueError):
            await upsert_features(session, features)


@pytest.mark.asyncio
async def test_recent_features_limit_validation():
    async with SessionFactory() as session:
        with pytest.raises(ValueError):
            await get_recent_features(
                session,
                "PULSEFEATUREUSDT",
                limit=0,
            )
