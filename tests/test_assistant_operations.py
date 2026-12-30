"""Exercise chat routing, fresh observations, missing data and operator follow-ups."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from pulserisk.api.main import app
from pulserisk.assistant import routes
from pulserisk.assistant.health import (
    WORKERS,
    feature_health,
)
from pulserisk.assistant.health import (
    read_health as monitoring_report,
)
from pulserisk.assistant.operations import (
    operator_intent,
)
from pulserisk.assistant.report import market_report
from pulserisk.storage.database import get_session
from pulserisk.trends.engine import MINUTE

NOW = datetime(2026, 12, 24, 12, 10, tzinfo=UTC)


def fixture(age=0, gap=None):
    workers = {
        key: dict(status="running", last_heartbeat=NOW, last_error="private-details")
        for key in WORKERS
    }
    state = dict(symbol="BTCUSDT", workers=workers, active_count=4)
    controller = SimpleNamespace(
        status=lambda: state,
        price_cache=SimpleNamespace(get_fresh=lambda *a, **kw: None),
    )
    rows = [
        SimpleNamespace(open_time=NOW - (i + 1 + age) * MINUTE)
        for i in range(61)
        if i != gap
    ]
    session = AsyncMock()
    from pulserisk.detection.online_iforest import FEATURE_NAMES

    features = [
        SimpleNamespace(
            feature_time=NOW - (age + i) * MINUTE,
            feature_version="v1",
            **{k: i if j < 5 else 1 for j, k in enumerate(FEATURE_NAMES)},
        )
        for i in (0, 1)
    ]
    session.scalars.side_effect = lambda stmt: SimpleNamespace(
        all=lambda: features if "market_features" in str(stmt) else rows
    )
    session.scalar.side_effect = lambda stmt: (
        rows[0] if "FROM candles" in str(stmt) else NOW - age * MINUTE
    )
    return controller, session


@pytest.mark.parametrize(
    "question,topic",
    [
        ("is kline ingestion is working etc..", "kline_ingestion"),
        ("i think kline is not working", "kline_ingestion"),
        ("K-line ingestion status?", "kline_ingestion"),
        ("Are k lines stuck?", "kline_ingestion"),
        ("but the 8 features are not moving", "feature_processing"),
        ("what about the features?", "feature_processing"),
        ("Is anomaly detection working?", "anomaly_detection"),
        ("Is my ticker live?", "live_price_ticker"),
        ("Which workers are running?", "status"),
        ("is everything working?", "status"),
        ("Is the database connected?", "status"),
        ("Why am I not getting any alerts?", "no_alerts"),
        ("What is PulseRisk?", "product"),
        ("What can you do?", "assistant"),
        ("What is relative volume?", "activity"),
        ("What does volatility mean?", "returns"),
        ("What are the eight features?", "features"),
        ("What is a kline?", "candles"),
        ("How does Online Isolation Forest work?", "alerts"),
        ("What is the difference between trend continuation and direction?", "trend"),
        ("How do I start monitoring?", "controls"),
        ("What is BTC price now?", "price"),
    ],
)
def test_operator_phrasing(question, topic):
    assert operator_intent(question).query == topic


@pytest.mark.parametrize(
    "question",
    [
        "What is the current BTCUSDT trend?",
        "What is the 15 minute direction forecast?",
        "Explain incident #42",
    ],
)
def test_existing_evidence_paths(question):
    assert operator_intent(question) is None


async def test_running_worker_can_be_stale_or_warming_up():
    ctrl, db = fixture(age=4)
    intent = operator_intent("Is kline ingestion running?")
    report = await monitoring_report(db, ctrl, intent, NOW)
    assert "data is stale" in report["lines"][0]
    assert "private-details" not in str(report)
    ctrl.status()["first_live_candle_open_time"] = NOW
    report = await monitoring_report(db, ctrl, intent, NOW)
    assert "First live close due" in str(report)
    assert "No recent candle" not in str(report)


async def test_gap_detected_even_with_recent_heartbeat():
    ctrl, db = fixture(gap=7)
    intent = operator_intent("Why are my features frozen?")
    report = await monitoring_report(db, ctrl, intent, NOW)
    assert "Yes," not in str(report)
    assert "7/61" in str(report) and "gaps" in str(report)
    assert "Features match" not in str(report)


async def test_missing_controller_and_wrong_market():
    intent = operator_intent("Is ETHUSDT kline ingestion running?")
    assert "unavailable" in str(await monitoring_report(None, None, intent))
    ctrl, db = fixture()
    assert "No worker status for ETHUSDT" in str(
        await monitoring_report(db, ctrl, intent)
    )
    db.scalars.assert_not_called()


def test_stored_price_never_presented_as_live():
    intent = operator_intent("What is the BTC price now?")
    text, _ = market_report(
        intent,
        dict(
            tool="get_overview",
            result={
                "latest_trade_price": 9,
                "latest_trade_time": "09:10",
                "latest_price_source": "kline",
            },
        ),
    )
    assert "Live quote unavailable" in text and "09:10" in text


@pytest.mark.parametrize("baseline", ["true", "false"])
async def test_streamed_chat_rechecks_worker_without_llm(monkeypatch, baseline):
    controller, db = fixture()
    monkeypatch.setenv("PULSERISK_ASSISTANT_BASELINE_MODE", baseline)
    monkeypatch.setattr(app.state, "monitoring_controller", controller, raising=False)
    monkeypatch.setattr(
        app.state, "assistant_checkpointer", InMemorySaver(), raising=False
    )
    monkeypatch.setattr(routes, "GroqChatClient", object)
    monkeypatch.setitem(app.dependency_overrides, get_session, lambda: db)
    cid = str(uuid4())
    conversation = SimpleNamespace(conversation_id=cid, title="QA")
    monkeypatch.setattr(
        routes, "_owned_conversation", AsyncMock(return_value=conversation)
    )
    monkeypatch.setattr(routes, "_session_owner", lambda request: "owner")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:

        async def ask(question):
            response = await client.post(
                "/api/assistant/chat",
                json={"conversation_id": cid, "message": question},
            )
            assert "event: complete" in response.text
            parts = [
                json.loads(line[6:])
                for line in response.text.splitlines()
                if line.startswith("data: ")
            ]
            assert parts[-1]["sources"][0]["source_ref"].startswith("market:query:get_")
            assert parts[-1]["route"] == "market"
            assert "private-details" not in response.text
            return "".join(p.get("text", "") for p in parts)

        for q in ("is k line ingestion working ?", "Is K‑line ingestion working?"):
            answer = await ask(q)
            assert "ingestion is running" in answer and len(answer) < 170
            assert "heartbeat" not in answer and "61/61" not in answer
        controller.status()["workers"]["kline_ingestion"]["status"] = "failed"
        assert "Kline ingestion failed" in await ask("check again")
        assert "kline ingestion is not running" in await ask("what about features?")
        assert "No fresh quote" in await ask("is my ticker live?")
        assert "Start all" in await ask("start monitoring")
        assert "61 consecutive" in await ask("What are the 8 features?")


@pytest.mark.parametrize(
    "question,tool,limit",
    [
        ("Show latest alerts", "get_alerts", 5),
        ("Show my last 3 incidents", "get_incidents", 3),
        ("Show the latest anomaly score", "get_scores", 1),
        ("Show the latest candles", "get_candles", 5),
        ("What is the last closed kline?", "get_candles", 1),
        ("Show latest features", "get_features", 1),
    ],
)
def test_latest_data_uses_local_tools(question, tool, limit):
    intent = operator_intent(question)
    assert (intent.market_tool, intent.limit) == (tool, limit)


async def test_brief_ingestion_answer_requires_fresh_live_close():
    ctrl, db = fixture()
    intent = operator_intent("just is k line ingestion working ?")
    answer = await monitoring_report(db, ctrl, intent, NOW)
    assert answer["lines"] == [
        "Yes, kline ingestion is running. Latest BTCUSDT candle closed at "
        "2026-12-24 12:10:00 UTC."
    ]
    db.scalars.assert_not_called()
    db.scalar.side_effect = None
    db.scalar.return_value = None
    answer = await monitoring_report(db, ctrl, intent, NOW)
    assert "no closed candle" in answer["lines"][0]


@pytest.mark.parametrize(
    "question",
    [
        "is all 8 features working",
        "Are all eight features working?",
        "what about all 8?",
        "are all eight okay?",
        "is 8features working?",
        "Are all 8 features functioning?",
        "is all 8 featuers working",
        "what about the eight features?",
        "8 features ok?",
    ],
)
async def test_feature_answers_are_brief_and_live(question):
    ctrl, db = fixture()
    intent = operator_intent(question)
    assert intent.query == "feature_processing"
    result = await monitoring_report(db, ctrl, intent, NOW)
    assert result["lines"] == [
        "Yes, all 8 features updated at 2026-12-24 12:10:00 UTC. "
        "5/8 values changed since the previous minute."
    ]


async def test_missing_invalid_or_old_features_cannot_confirm_health():

    from pulserisk.detection.online_iforest import FEATURE_NAMES

    ctrl, _ = fixture()
    row = SimpleNamespace(feature_time=NOW, **dict.fromkeys(FEATURE_NAMES, 0.0))
    setattr(row, FEATURE_NAMES[0], float("nan"))
    assert "Only 7/8" in str(feature_health(ctrl.status(), [row], NOW, 61, NOW))
    row.feature_time = NOW - MINUTE
    assert "out of sync" in str(feature_health(ctrl.status(), [row], NOW, 61, NOW))
    assert "no feature update" in str(feature_health(ctrl.status(), [], NOW, 61, NOW))


@pytest.mark.parametrize(
    "key,value",
    [
        ("return_1h", -1),
        ("volatility_1h", -0.001),
        ("volatility_5m", None),
        ("volume_imbalance_1m", 1.1),
        ("trade_count_ratio", -1),
        ("relative_volume_1m", -1),
        ("log_return_1m", float("inf")),
    ],
)
def test_invalid_feature_ranges(key, value):
    from pulserisk.detection.online_iforest import FEATURE_NAMES

    ctrl, _ = fixture()
    row = SimpleNamespace(feature_time=NOW, **dict.fromkeys(FEATURE_NAMES, 0.0))
    setattr(row, key, value)
    result = feature_health(ctrl.status(), [row], NOW, 61, NOW)
    assert result["status"] == "degraded" and key in result["issues"]
    assert result["lag_seconds"] == 0


async def test_feature_continuity_session_start_and_lag():
    ctrl, db = fixture()
    state = ctrl.status()
    rows = (await db.scalars("market_features")).all()
    rows[1].feature_time -= MINUTE
    report = feature_health(state, rows, NOW, 61, NOW)
    assert report["status"] == "degraded" and report["gaps"] == 1
    report = feature_health(state, rows, NOW + MINUTE, 61, NOW + MINUTE)
    assert report["lag_seconds"] == 60 and report["status"] == "degraded"
    assert feature_health(state, rows, NOW, 61, NOW + 3 * MINUTE)["status"] == "stale"
    state["first_live_feature_time"] = NOW + MINUTE
    assert feature_health(state, rows, NOW, 61, NOW)["status"] == "warming_up"
    state["workers"]["feature_processing"]["status"] = "stopped"
    assert feature_health(state, rows, NOW, 61, NOW)["status"] == "stopped"


async def test_api_storage_and_tool_failure(monkeypatch):
    ctrl, db = fixture()
    monkeypatch.setattr(app.state, "monitoring_controller", ctrl, raising=False)
    monkeypatch.setattr(
        app.state, "assistant_checkpointer", InMemorySaver(), raising=False
    )
    monkeypatch.setitem(app.dependency_overrides, get_session, lambda: db)
    monkeypatch.setattr(routes, "_session_owner", lambda request: "owner")
    monkeypatch.setattr(routes, "GroqChatClient", object)
    cid = str(uuid4())
    owned = AsyncMock(side_effect=ConnectionError("private-details"))
    monkeypatch.setattr(routes, "_owned_conversation", owned)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:

        async def ask():
            response = await c.post(
                "/api/assistant/chat",
                json={"conversation_id": cid, "message": "Is ingestion working?"},
            )
            assert "private-details" not in response.text
            return response

        response = await ask()
        assert response.status_code == 503 and "unavailable" in response.text
        owned.side_effect = None
        owned.return_value = SimpleNamespace(conversation_id=cid, title="QA")
        db.scalar.side_effect = None
        db.scalar.return_value = None
        assert "no closed candle" in (await ask()).text
        db.scalar.side_effect = RuntimeError("private-details")
        failure = await ask()
        assert "get_ingestion_health retrieval failed" in failure.text
        assert (
            '"sources": []' in failure.text
            and "ingestion is running" not in failure.text
        )
        db.rollback.assert_awaited_once()


async def test_semantic_route_clarification_and_fresh_followup():
    from langchain_core.messages import HumanMessage

    from pulserisk.assistant.graph import build_assistant_graph

    ctrl, db = fixture()
    llm = SimpleNamespace(
        route_assistant_question=AsyncMock(
            side_effect=[
                {"route": "market", "market_tool": "get_feature_health"},
                {"route": "general"},
            ]
        )
    )
    graph = build_assistant_graph(
        session=db,
        controller=ctrl,
        embedding_provider=None,
        llm_client=llm,
        checkpointer=InMemorySaver(),
    )

    async def ask(question):
        return await graph.ainvoke(
            {"messages": [HumanMessage(content=question)]},
            {"configurable": {"thread_id": "qa"}},
        )

    first = await ask("Are the derived measurements arriving on schedule?")
    assert first["sources"][0]["source_ref"] == "market:query:get_feature_health"
    ambiguous = await ask("Show me its latest value.")
    assert "Which feature" in ambiguous["assistant_text"]
    await ask("What is the latest trade count ratio?")
    await ask("Which one is delayed?")
    await ask("Why?")
    count = db.scalars.await_count
    last = await ask("Show me its latest value.")
    assert db.scalars.await_count > count
    assert "trade_count_ratio" in last["assistant_text"]
    assert "relative_volume_1m" not in last["assistant_text"]
    uncertain = await ask("Is my dashboard purple?")
    assert "Do you mean" in uncertain["assistant_text"] and not uncertain["sources"]
