import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from pulserisk.ingestion.kline_service import BinanceKlineIngestor
from pulserisk.ingestion.klines import (
    BinanceKlineStream,
    InvalidKlineMessage,
    parse_kline_message,
    parse_kline_record,
)
from pulserisk.market.candles import CandleSnapshot

OPEN_MS = 1767225600000
REST_ROW = [
    OPEN_MS,
    "100.00",
    "110.00",
    "90.00",
    "105.00",
    "2.500",
    OPEN_MS + 59_999,
    "260.00",
    17,
    "1.250",
    "130.00",
    "0",
]


def make_candle(open_time: datetime) -> CandleSnapshot:
    return CandleSnapshot(
        exchange="binance",
        market_type="spot",
        symbol="BTCUSDT",
        interval="1m",
        open_time=open_time,
        close_time=open_time + timedelta(minutes=1) - timedelta(milliseconds=1),
        open=Decimal("100"),
        high=Decimal("110"),
        low=Decimal("90"),
        close=Decimal("105"),
        volume=Decimal("2.5"),
        quote_volume=Decimal("260"),
        buy_volume=Decimal("1.25"),
        sell_volume=Decimal("1.25"),
        trade_count=17,
        is_finalized=True,
    )


def test_rest_kline_parser_maps_binance_fields():
    candle = parse_kline_record("btcusdt", "1m", REST_ROW, finalized=True)

    assert candle.symbol == "BTCUSDT"
    assert candle.open == Decimal("100.00")
    assert candle.high == Decimal("110.00")
    assert candle.low == Decimal("90.00")
    assert candle.close == Decimal("105.00")
    assert candle.volume == Decimal("2.500")
    assert candle.quote_volume == Decimal("260.00")
    assert candle.trade_count == 17
    assert candle.buy_volume == Decimal("1.250")
    assert candle.sell_volume == Decimal("1.250")
    assert candle.is_finalized is True


def test_websocket_parser_maps_live_kline_event():
    message = {
        "e": "kline",
        "s": "BTCUSDT",
        "k": {
            "t": OPEN_MS,
            "T": OPEN_MS + 59_999,
            "s": "BTCUSDT",
            "i": "1m",
            "o": "100",
            "h": "110",
            "l": "90",
            "c": "108",
            "v": "3",
            "n": 20,
            "x": False,
            "q": "320",
            "V": "1.5",
            "Q": "160",
        },
    }

    candle = parse_kline_message(json.dumps(message))

    assert candle.close == Decimal("108")
    assert candle.volume == Decimal("3")
    assert candle.buy_volume == Decimal("1.5")
    assert candle.sell_volume == Decimal("1.5")
    assert candle.trade_count == 20
    assert candle.is_finalized is False


@pytest.mark.parametrize(
    "row",
    [
        REST_ROW[:-1],
        [*REST_ROW[:9], "3.0", *REST_ROW[10:]],
        [*REST_ROW[:5], "1", *REST_ROW[6:]],
    ],
)
def test_invalid_rest_kline_rows_are_rejected(row):
    with pytest.raises(InvalidKlineMessage):
        parse_kline_record("BTCUSDT", "1m", row)


def test_invalid_websocket_event_is_rejected():
    with pytest.raises(InvalidKlineMessage):
        parse_kline_message('{"e":"trade"}')


def test_kline_stream_url_and_interval_validation():
    stream = BinanceKlineStream("btcusdt")

    assert stream.symbol == "BTCUSDT"
    assert stream.url.endswith("/btcusdt@kline_1m")

    with pytest.raises(ValueError):
        BinanceKlineStream("BTCUSDT", "5m")


class FakeSession:
    def __init__(self, latest_open_time):
        self.latest_open_time = latest_open_time

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    async def scalar(self, statement):
        return self.latest_open_time


class FakeSessionFactory:
    def __init__(self, latest_open_time):
        self.latest_open_time = latest_open_time

    def __call__(self):
        return FakeSession(self.latest_open_time)


class FakeHistory:
    def __init__(self, batches):
        self.batches = batches
        self.request = None
        self.requests = []

    def iter_candles(self, symbol, interval, start_ms, end_ms):
        self.request = (symbol, interval, start_ms, end_ms)
        self.requests.append(self.request)

        async def pages():
            for batch in self.batches:
                yield batch

        return pages()


class FakeCandleProcessor:
    def __init__(self):
        self.batches = []

    async def process_minute_candles(self, batch):
        self.batches.append(list(batch))
        return {"1m": len(batch), "5m": 0, "15m": 0, "1h": 0}

    async def process_minute_candle(self, candle):
        return await self.process_minute_candles([candle])


@pytest.mark.asyncio
async def test_backfill_resumes_from_latest_persisted_minute():
    latest = datetime(2026, 1, 1, tzinfo=UTC)
    now = latest + timedelta(days=10)
    historical_candle = make_candle(latest + timedelta(minutes=1))
    history = FakeHistory([[historical_candle]])
    processor = FakeCandleProcessor()

    ingestor = BinanceKlineIngestor(
        stream=SimpleNamespace(symbol="BTCUSDT"),
        session_factory=FakeSessionFactory(latest),
        history_client=history,
        candle_processor=processor,
    )

    count = await ingestor.backfill(backfill_days=7, now=now)

    assert count == 1
    assert history.request == (
        "BTCUSDT",
        "1m",
        int(latest.timestamp() * 1000),
        int(now.timestamp() * 1000),
    )
    assert processor.batches == [[historical_candle]]


@pytest.mark.asyncio
async def test_backfill_re_fetches_recovery_window_when_latest_is_within_lookback():
    latest = datetime(2026, 1, 1, tzinfo=UTC)
    now = latest + timedelta(hours=2)
    recovery_start = now.replace(second=0, microsecond=0) - timedelta(days=7)
    history = FakeHistory([])
    processor = FakeCandleProcessor()

    ingestor = BinanceKlineIngestor(
        stream=SimpleNamespace(symbol="BTCUSDT"),
        session_factory=FakeSessionFactory(latest),
        history_client=history,
        candle_processor=processor,
    )

    count = await ingestor.backfill(backfill_days=7, now=now)

    assert count == 0
    assert history.request == (
        "BTCUSDT",
        "1m",
        int(recovery_start.timestamp() * 1000),
        int(now.timestamp() * 1000),
    )


@pytest.mark.asyncio
async def test_backfill_uses_lookback_when_no_candles_are_stored():
    now = datetime(2026, 1, 8, tzinfo=UTC)
    history = FakeHistory([])
    processor = FakeCandleProcessor()
    ingestor = BinanceKlineIngestor(
        stream=SimpleNamespace(symbol="BTCUSDT"),
        session_factory=FakeSessionFactory(None),
        history_client=history,
        candle_processor=processor,
    )

    count = await ingestor.backfill(backfill_days=7, now=now)

    assert count == 0
    assert history.request[2] == int((now - timedelta(days=7)).timestamp() * 1000)


def make_kline_message(open_time: datetime) -> str:
    open_ms = int(open_time.timestamp() * 1000)
    return json.dumps(
        {
            "e": "kline",
            "s": "BTCUSDT",
            "k": {
                "t": open_ms,
                "T": open_ms + 59_999,
                "s": "BTCUSDT",
                "i": "1m",
                "o": "100",
                "h": "110",
                "l": "90",
                "c": "105",
                "v": "2.5",
                "n": 17,
                "x": True,
                "q": "260",
                "V": "1.25",
                "Q": "130",
            },
        }
    )


class ReconnectingFakeStream:
    symbol = "BTCUSDT"

    def __init__(self, messages):
        self.payloads = messages

    def messages(self, limit=None, *, on_connect=None):
        async def stream():
            if on_connect is not None:
                await on_connect()
            yield self.payloads[0]
            yield self.payloads[1]
            if on_connect is not None:
                await on_connect()
            yield self.payloads[2]

        return stream()


@pytest.mark.asyncio
async def test_monitoring_start_skips_stopped_session_downtime_but_recovers_reconnect_gap():
    session_started = datetime(2026, 1, 1, 0, 0, 30, tzinfo=UTC)
    first_live_open = datetime(2026, 1, 1, 0, 1, tzinfo=UTC)
    recovered_candle = make_candle(datetime(2026, 1, 1, 0, 2, tzinfo=UTC))
    history = FakeHistory([[recovered_candle]])
    processor = FakeCandleProcessor()
    stream = ReconnectingFakeStream(
        [
            make_kline_message(datetime(2026, 1, 1, 0, 0, tzinfo=UTC)),
            make_kline_message(first_live_open),
            make_kline_message(datetime(2026, 1, 1, 0, 3, tzinfo=UTC)),
        ]
    )
    ingestor = BinanceKlineIngestor(
        stream=stream,
        session_factory=FakeSessionFactory(None),
        history_client=history,
        candle_processor=processor,
    )

    summary = await ingestor.run(
        startup_backfill=False,
        session_started_at=session_started,
        first_live_candle_open_time=first_live_open,
    )

    assert summary.historical_candles == 0
    assert summary.persisted_updates == 2
    assert len(history.requests) == 1
    assert history.request[2] == int(first_live_open.timestamp() * 1000)
    assert processor.batches == [
        [make_candle(first_live_open)],
        [recovered_candle],
        [make_candle(datetime(2026, 1, 1, 0, 3, tzinfo=UTC))],
    ]
