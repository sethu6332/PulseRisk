"""Isolated fixtures for state, model, database, API and graph contracts."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from pulserisk.api.main import app
from pulserisk.assistant.graph import build_assistant_graph
from pulserisk.assistant.trends import trend_intent
from pulserisk.market.candles import CandleSnapshot
from pulserisk.storage.candle_repository import upsert_candles
from pulserisk.storage.database import SessionFactory, get_session
from pulserisk.trends import routes
from pulserisk.trends.engine import MINUTE, replay_candles, transition
from pulserisk.trends.model import load_model
from pulserisk.trends.routes import prediction
from pulserisk.trends.service import process_trends

START = datetime(2098, 1, 1, tzinfo=UTC)


def candles():
    records = []
    for i in range(240):
        t = START + i * MINUTE
        price = Decimal(
            65000 + min(32, max(0, i - 130)) * 25 + max(0, i - 205) * 30 + i % 2
        )
        records.append(
            CandleSnapshot(
                "binance",
                "spot",
                "BTCUSDT",
                "1m",
                t,
                t + MINUTE,
                price,
                price,
                price,
                price,
                Decimal(2),
                2 * price,
                Decimal(1),
                Decimal(1),
                5,
                True,
            )
        )
    return records


def test_hysteresis():
    previous = None
    result = []
    for z in [1.25, 1.25, 1.25, 0.36, 0.35, 0.35, 0.4, -2, -2, -2, 0, 0, 0]:
        side, goal, run = transition(z, previous)
        previous = SimpleNamespace(side=side, goal=goal, run=run)
        result.append(side)
    assert result == [0, 0, 1, 1, 1, 1, 1, 1, 1, -1, -1, -1, 0]


def test_resume_gap_and_cutoff():
    c = candles()
    model = load_model()
    assert load_model() is model
    with pytest.raises(ValueError, match="overlap"):
        model.predict(model.trained_through, {})
    rows = replay_candles(c, [], model, START, START + 240 * MINUTE)
    r = next(x for x in rows if x.p5 is not None)
    assert 0 <= r.p15 <= r.p5 <= 1 and r.survived15
    assert any(row.survived5 is False for row in rows)
    assert any(row.ended and row.side == 1 for row in rows)
    assert all(x.p5 is None for x in rows if not x.side or not x.ready)
    split = replay_candles(c[:150], [], model, START, START + 150 * MINUTE)
    verdict = split[-1].p5
    assert verdict is not None and split[-1].survived5 is None
    tail = replay_candles(c[90:], split[-60:], model, START, START + 240 * MINUTE)
    assert split[-1].survived5 and split[-1].p5 == verdict
    assert [x.p15 for x in tail] == [x.p15 for x in rows[-90:]]
    gap = replay_candles(c[:150] + c[151:], [], model, START, START + 240 * MINUTE)
    assert not gap[-1].ready and gap[-1].p5 is None
    assert gap[89].survived15 is None


@pytest.mark.parametrize(
    "p5,p15,label",
    [(0.4, 0.2, "≤5 min"), (0.7, 0.5, "5–15 min"), (0.9, 0.7, ">15 min")],
)
def test_supported_median(p5, p15, label):
    r = SimpleNamespace(
        p5=p5,
        p15=p15,
        as_of=START,
        created_at=START,
        version="v",
        replay=False,
        survived5=None,
        survived15=None,
    )
    assert prediction(r)["median_range"] == label


@pytest.mark.parametrize(
    "question",
    [
        "What is the current BTCUSDT trend?",
        "How long has this trend lasted?",
        "What is the probability it continues for another 15 minutes?",
        "Is the current trend weakening?",
        "Show the last five completed trends.",
    ],
)
def test_trend_intents(question):
    assert trend_intent(question).market_tool == (
        "get_trend_history" if "five" in question else "get_trend"
    )


async def test_closed_candle_pipeline_api_and_assistant(monkeypatch):
    c = candles()
    now = START + 239 * MINUTE
    monkeypatch.setattr(routes, "datetime", SimpleNamespace(now=lambda tz: now))
    async with SessionFactory() as session:

        async def db():
            yield session

        monkeypatch.setitem(app.dependency_overrides, get_session, db)
        try:
            await upsert_candles(
                session, c[:220] + [replace(c[220], is_finalized=False)]
            )
            await process_trends(session, "BTCUSDT", START, now)
            await session.flush()
            assert not await process_trends(session, "BTCUSDT", START, now)
            await upsert_candles(session, c[220:])
            assert await process_trends(session, "BTCUSDT", START, now) == 19
            await session.flush()
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                base = "/api/markets/BTCUSDT/trends/"
                state = (await client.get(base + "current")).json()
                assert state["regime"] == "UPTREND"
                assert state["prediction"]["version"] == load_model().version
                pred = (await client.get(base + "predictions")).json()["predictions"]
                assert pred[0]["as_of"] == state["as_of"]
                assert pred[0]["horizons"][0]["survived"] is None
                assert pred[15]["horizons"][1]["brier"] is not None
                assert (await client.get(base + "episodes")).json()["episodes"]
                assert (await client.get(base + "timeline")).json()["minutes"]
                assert (
                    await client.get(base + "episodes?limit=501")
                ).status_code == 422
                assert (
                    await client.get(base.replace("BTC", "ETH") + "current")
                ).status_code == 404
            graph = build_assistant_graph(
                session=session,
                embedding_provider=None,
                llm_client=None,
                checkpointer=InMemorySaver(),
            )
            for q, phrase in [
                ("Is this trend weakening?", "15 minutes"),
                ("Show the last five completed trends", "UPTREND"),
            ]:
                answer = await graph.ainvoke(
                    {"messages": [HumanMessage(content=q)]},
                    config={"configurable": {"thread_id": "trend"}},
                )
                assert phrase in answer["assistant_text"]
                assert "[[market:query:get_trend" in answer["assistant_text"]
            now += MINUTE
            assert (await routes.current("BTCUSDT", session))["status"] == "warming_up"
            assert await process_trends(session, "BTCUSDT", START, now) == 1
            await session.flush()
            now += 3 * MINUTE
            state = await routes.current("BTCUSDT", session)
            assert state["status"] == "stale" and not state["prediction"]
        finally:
            await session.rollback()


@pytest.mark.parametrize(
    "question",
    [
        "What is the predicted market direction in 5 minutes?",
        "What is the probability of an uptrend in 15 minutes?",
        "Is the current uptrend likely to transition into a downtrend?",
        "What is the probability of a sideways market?",
        "How accurate have recent direction forecasts been?",
    ],
)
def test_direction_intents(question):
    tool = "get_direction_accuracy" if "accurate" in question else "get_direction"
    assert trend_intent(question).market_tool == tool


async def test_direction_endpoint_asof_and_outcomes(monkeypatch):
    import numpy as np

    from pulserisk.assistant.trends import direction_report
    from pulserisk.storage.models import DirectionForecast, TrendMinute
    from pulserisk.trends.direction import NAMES, load_direction

    c = candles()
    origin = START + 130 * MINUTE
    now = origin
    monkeypatch.setattr(routes, "datetime", SimpleNamespace(now=lambda tz: now))
    artifact = load_direction()
    assert artifact is load_direction()
    assert set(artifact["models"]) == {"5", "15"}
    async with SessionFactory() as session:

        async def db():
            yield session

        monkeypatch.setitem(app.dependency_overrides, get_session, db)
        try:
            # Ignore the open candle and any future rows.
            await upsert_candles(
                session,
                c[:130] + [replace(c[130], is_finalized=False)] + c[131:145] + c[146:],
            )
            await process_trends(session, "BTCUSDT", origin, now)
            await session.flush()
            key = ("BTCUSDT", origin)
            saved = await session.get(DirectionForecast, key)
            assert saved.current_state == 1 and not saved.replay
            assert saved.actual5 is None and saved.actual15 is None
            original = saved.probabilities5.copy()
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                url = "/api/markets/BTCUSDT/trends/direction"
                response = (await client.get(url)).json()
                assert (
                    "No settled live"
                    in direction_report(response, "get_direction_accuracy")[0]
                )
                f = response["forecast"]
                assert (
                    f["current"] == "SIDEWAYS" and f["version"] == artifact["version"]
                )
                for h in f["horizons"]:
                    assert set(h["probabilities"]) == set(NAMES)
                    assert sum(h["probabilities"].values()) == pytest.approx(1)
                    assert (
                        h["target_time"] == (origin + h["minutes"] * MINUTE).isoformat()
                    )
                assert (await client.get(url + "?limit=501")).status_code == 422
            await upsert_candles(session, [c[130]])
            for i in range(1, 16):
                now = origin + i * MINUTE
                assert await process_trends(session, "BTCUSDT", origin, now) == 1
                await session.flush()
                assert saved.probabilities5 == original
                assert (saved.actual5 is not None) == (i >= 5)
                assert (saved.actual15 is not None) == (i >= 15)
                if i in (5, 15):
                    observed = await session.get(TrendMinute, ("BTCUSDT", now))
                    assert getattr(saved, f"actual{i}") == observed.side + 1
            assert saved.actual15 == 2
            final = await routes.direction("BTCUSDT", session, 20)
            assert final["live"][1]["count"] == 1
            assert "/1 correct" in direction_report(final, "get_direction_accuracy")[1]
            assert final["forecast"]["as_of"] == now
            assert not np.allclose(
                original,
                list(final["forecast"]["horizons"][0]["probabilities"].values()),
            )
            # An unfilled candle gap cannot yield a verified label.
            gap = now

            now += 20 * MINUTE
            await process_trends(session, "BTCUSDT", origin, now)
            missing = await session.get(DirectionForecast, ("BTCUSDT", gap))
            assert missing.actual5 is None
            assert (await routes.direction("BTCUSDT", session, 1))["forecast"] is None
        finally:
            await session.rollback()
