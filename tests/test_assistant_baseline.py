import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from starlette.requests import Request

from pulserisk.assistant import routes
from pulserisk.assistant.schemas import AssistantChatRequest
from pulserisk.evaluation.assistant_baseline import _baseline_turn_events


class FakeGraph:
    def __init__(self):
        self.messages = []
        self.updated = False
        self.astream_called = False

    async def aget_state(self, config):
        return SimpleNamespace(values={"messages": list(self.messages)})

    async def aupdate_state(self, config, values, as_node=None):
        self.messages.extend(values["messages"])
        self.updated = True

    async def astream(self, *args, **kwargs):
        self.astream_called = True
        yield "custom", {"type": "token", "text": "Existing "}
        yield "custom", {"type": "token", "text": "workflow"}
        yield "values", {
            "messages": [
                HumanMessage(content="existing route"),
                AIMessage(
                    content="Existing workflow",
                    additional_kwargs={"route": "general", "sources": []},
                ),
            ]
        }


class FakeLLM:
    def __init__(self, tokens=None, error=None):
        self.tokens = tokens or ["A useful ", "general answer."]
        self.error = error
        self.received_messages = []

    async def stream_assistant_response(self, messages):
        self.received_messages.append(messages)
        if self.error:
            raise self.error
        for token in self.tokens:
            yield token


class FakeSession:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


def make_turn(message):
    conversation = SimpleNamespace(
        conversation_id=str(uuid4()),
        title="New chat",
        updated_at=None,
    )
    body = SimpleNamespace(message=message)
    return conversation, body


def decode_event(event):
    event_name, payload = event.strip().split("\ndata: ", maxsplit=1)
    return event_name.removeprefix("event: "), json.loads(payload)


async def run_baseline(graph, llm, conversation, body, session):
    config = {"configurable": {"thread_id": conversation.conversation_id}}
    return [
        decode_event(event)
        async for event in _baseline_turn_events(
            graph, llm, config, conversation, body, session
        )
    ]


@pytest.mark.asyncio
async def test_baseline_answers_normal_general_knowledge_question():
    graph, llm, session = FakeGraph(), FakeLLM(), FakeSession()
    conversation, body = make_turn("Why is the sky blue?")
    events = await run_baseline(graph, llm, conversation, body, session)

    assert [name for name, _ in events] == ["token", "token", "complete"]
    assert events[-1][1]["route"] == "general"
    assert llm.received_messages[0][-1] == {
        "role": "user",
        "content": "Why is the sky blue?",
    }
    assert graph.updated
    assert session.commits == 1


@pytest.mark.asyncio
async def test_baseline_includes_history_across_consecutive_messages():
    graph, llm, session = FakeGraph(), FakeLLM(), FakeSession()
    first_conversation, first_body = make_turn("My name is Alex.")
    await run_baseline(graph, llm, first_conversation, first_body, session)

    second_body = SimpleNamespace(message="What is my name?")
    second_events = await run_baseline(
        graph, llm, first_conversation, second_body, session
    )
    second_prompt = llm.received_messages[1]

    assert {"role": "user", "content": "My name is Alex."} in second_prompt
    assert {"role": "assistant", "content": "A useful general answer."} in second_prompt
    assert second_prompt[-1] == {
        "role": "user",
        "content": "What is my name?",
    }
    assert second_events[-1][0] == "complete"
    assert len(graph.messages) == 4
    assert session.commits == 2


@pytest.mark.asyncio
async def test_baseline_streams_tokens_then_successful_completion():
    graph, llm, session = FakeGraph(), FakeLLM(["first", " second"]), FakeSession()
    conversation, body = make_turn("Give me a short greeting.")
    events = await run_baseline(graph, llm, conversation, body, session)

    assert events[0] == ("token", {"text": "first"})
    assert events[1] == ("token", {"text": " second"})
    assert events[-1][0] == "complete"
    assert graph.messages[-1].content == "first second"


@pytest.mark.asyncio
async def test_baseline_provider_failure_emits_error_and_rolls_back():
    graph = FakeGraph()
    llm = FakeLLM(error=RuntimeError("provider unavailable"))
    session = FakeSession()
    conversation, body = make_turn("Tell me a fact.")
    events = await run_baseline(graph, llm, conversation, body, session)

    assert events[-1][0] == "error"
    assert "provider availability" in events[-1][1]["message"]
    assert session.rollbacks == 1
    assert session.commits == 0
    assert graph.messages == []


@pytest.mark.asyncio
async def test_baseline_persists_user_and_final_assistant_messages():
    graph, llm, session = FakeGraph(), FakeLLM(), FakeSession()
    conversation, body = make_turn("Explain recursion.")
    await run_baseline(graph, llm, conversation, body, session)

    assert [message.type for message in graph.messages] == ["human", "ai"]
    assert graph.messages[0].content == "Explain recursion."
    assert graph.messages[1].content == "A useful general answer."
    assert graph.messages[1].additional_kwargs["baseline_mode"] is True
    assert session.commits == 1
    assert conversation.title == "Explain recursion."


@pytest.mark.asyncio
async def test_baseline_disabled_keeps_existing_graph_streaming(monkeypatch):
    monkeypatch.setenv("PULSERISK_ASSISTANT_BASELINE_MODE", "false")
    graph, session = FakeGraph(), FakeSession()
    conversation, _ = make_turn("existing workflow question")
    body = AssistantChatRequest(
        conversation_id=conversation.conversation_id,
        message="existing workflow question",
    )

    async def owned_conversation(*args, **kwargs):
        return conversation

    monkeypatch.setattr(routes, "_session_owner", lambda request: "owner")
    monkeypatch.setattr(routes, "_owned_conversation", owned_conversation)
    monkeypatch.setattr(routes, "_graph", lambda request, db: graph)

    request = Request({
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/assistant/chat",
        "raw_path": b"/api/assistant/chat",
        "query_string": b"",
        "headers": [],
        "server": ("testserver", 80),
        "client": ("testclient", 123),
    })
    response = await routes.assistant_chat(body, request, session)
    chunks = [chunk async for chunk in response.body_iterator]
    payload = b"".join(
        chunk if isinstance(chunk, bytes) else chunk.encode() for chunk in chunks
    )

    assert graph.astream_called
    assert b"event: token" in payload
    assert b"event: complete" in payload
    assert session.commits == 1


@pytest.mark.asyncio
async def test_legacy_baseline_flag_cannot_bypass_graph(monkeypatch):
    monkeypatch.setenv("PULSERISK_ASSISTANT_BASELINE_MODE", "true")
    graph, session = FakeGraph(), FakeSession()
    llm = FakeLLM(["direct Groq response"])
    conversation, _ = make_turn("What is photosynthesis?")
    body = AssistantChatRequest(
        conversation_id=conversation.conversation_id,
        message="What is photosynthesis?",
    )

    async def owned_conversation(*args, **kwargs):
        return conversation

    monkeypatch.setattr(routes, "_session_owner", lambda request: "owner")
    monkeypatch.setattr(routes, "_owned_conversation", owned_conversation)
    monkeypatch.setattr(routes, "_graph", lambda request, db: graph)
    monkeypatch.setattr(routes, "GroqChatClient", lambda: llm)

    request = Request({
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/assistant/chat",
        "raw_path": b"/api/assistant/chat",
        "query_string": b"",
        "headers": [],
        "server": ("testserver", 80),
        "client": ("testclient", 123),
    })
    response = await routes.assistant_chat(body, request, session)
    chunks = [chunk async for chunk in response.body_iterator]
    payload = b"".join(
        chunk if isinstance(chunk, bytes) else chunk.encode() for chunk in chunks
    )

    assert graph.astream_called
    assert not graph.updated
    assert b"direct Groq response" not in payload
    assert b"event: complete" in payload
    assert session.commits == 1
