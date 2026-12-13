"""Concurrency and streaming-failure tests for assistant chat turns."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from starlette.requests import Request

from pulserisk.assistant.locks import ConversationLockRegistry
from pulserisk.assistant.schemas import AssistantChatRequest


@pytest.mark.asyncio
async def test_same_conversation_turns_are_serialized():
    registry = ConversationLockRegistry()
    order = []
    release_first = asyncio.Event()
    first_started = asyncio.Event()

    async def turn(name):
        async with registry.hold("conversation-1"):
            order.append(f"{name}:start")
            if name == "first":
                first_started.set()
                await release_first.wait()
            order.append(f"{name}:end")

    first = asyncio.create_task(turn("first"))
    await first_started.wait()
    second = asyncio.create_task(turn("second"))
    await asyncio.sleep(0)
    assert order == ["first:start"]
    release_first.set()
    await asyncio.gather(first, second)

    assert order == [
        "first:start",
        "first:end",
        "second:start",
        "second:end",
    ]
    assert registry.active_conversations == 0


@pytest.mark.asyncio
async def test_different_conversations_can_run_concurrently():
    registry = ConversationLockRegistry()
    gate = asyncio.Event()
    entered = set()

    async def turn(conversation_id):
        async with registry.hold(conversation_id):
            entered.add(conversation_id)
            if len(entered) == 2:
                gate.set()
            await gate.wait()

    await asyncio.wait_for(
        asyncio.gather(turn("conversation-a"), turn("conversation-b")),
        timeout=1,
    )
    assert entered == {"conversation-a", "conversation-b"}
    assert registry.active_conversations == 0


@pytest.mark.asyncio
async def test_cancelled_waiter_releases_registry_reference():
    registry = ConversationLockRegistry()
    entered = asyncio.Event()
    release = asyncio.Event()

    async def holder():
        async with registry.hold("conversation-c"):
            entered.set()
            await release.wait()

    first = asyncio.create_task(holder())
    await entered.wait()

    async def waiter():
        async with registry.hold("conversation-c"):
            return None

    second = asyncio.create_task(waiter())
    await asyncio.sleep(0)
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await second
    release.set()
    await first

    assert registry.active_conversations == 0


def _request():
    return Request({
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/assistant/chat",
        "raw_path": b"/api/assistant/chat",
        "query_string": b"",
        "headers": [(b"cookie", b"assistant_session=opaque-test-session")],
        "server": ("testserver", 80),
        "client": ("testclient", 12345),
    })


@pytest.mark.asyncio
async def test_provider_failure_during_stream_is_abstained_and_rolled_back(
    monkeypatch,
):
    from pulserisk.assistant import routes
    monkeypatch.setenv("PULSERISK_ASSISTANT_BASELINE_MODE", "false")

    conversation_id = "2d454f2f-0a4d-4e8f-bb14-7c6c71f18f42"
    conversation = SimpleNamespace(
        conversation_id=conversation_id,
        title="New chat",
        updated_at=None,
    )

    async def owned_conversation(*args, **kwargs):
        return conversation

    class FailingGraph:
        async def astream(self, *args, **kwargs):
            yield "custom", {"type": "token", "text": "partial"}
            raise RuntimeError("Bearer never-log-this-provider-secret")

    monkeypatch.setattr(routes, "_owned_conversation", owned_conversation)
    monkeypatch.setattr(routes, "_session_owner", lambda request: "owner-hash")
    monkeypatch.setattr(routes, "_graph", lambda *args: FailingGraph())

    session = SimpleNamespace(rollback=AsyncMock(), commit=AsyncMock())
    response = await routes.assistant_chat(
        AssistantChatRequest(
            conversation_id=conversation_id,
            message="Investigate the current incident.",
        ),
        _request(),
        session,
    )

    events = [chunk async for chunk in response.body_iterator]
    combined = "".join(
        item.decode() if isinstance(item, bytes) else item
        for item in events
    )
    assert "event: token" in combined
    assert "event: error" in combined
    assert "Assistant request failed." in combined
    assert "never-log-this-provider-secret" not in combined
    session.rollback.assert_awaited_once()
