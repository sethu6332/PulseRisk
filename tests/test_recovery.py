import pytest

from pulserisk.ingestion.recovery import BinanceTradeRecovery


@pytest.mark.asyncio
async def test_invalid_recovery_range():
    recovery = BinanceTradeRecovery()

    with pytest.raises(ValueError):
        await recovery.recover_gap("BTCUSDT", 100, 99)

    with pytest.raises(ValueError):
        await recovery.recover_gap("BTCUSDT", -1, 100)


def test_invalid_page_size():
    with pytest.raises(ValueError):
        BinanceTradeRecovery(page_size=1001)


def test_missing_trade_range_detects_gap():
    from pulserisk.ingestion.recovery import missing_trade_range

    assert missing_trade_range(100, 105) == (101, 104)


def test_missing_trade_range_returns_none_when_contiguous():
    from pulserisk.ingestion.recovery import missing_trade_range

    assert missing_trade_range(100, 101) is None


def test_missing_trade_range_without_previous_trade():
    from pulserisk.ingestion.recovery import missing_trade_range

    assert missing_trade_range(None, 105) is None
