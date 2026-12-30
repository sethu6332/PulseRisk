from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from pulserisk.assistant.graph import build_assistant_graph


class FakeLLM:
    async def route_assistant_question(self, question):
        from pulserisk.assistant.router import deterministic_route

        return deterministic_route(question)

    async def stream_assistant_response(self, messages):
        yield "## Answer\nI do not have retrieved source material for this request."
        yield "\n\n## Observed facts\n- No records retrieved."
        yield "\n\n## Hypotheses\n- No hypothesis is supported."


class FakeEmbeddings:
    model_name = "assistant-test"

    async def embed_texts(self, texts):
        return [[1.0, 0.0] for _ in texts]


async def test_general_graph_uses_persistent_thread_messages_and_custom_token_stream():
    graph = build_assistant_graph(
        session=object(),
        embedding_provider=FakeEmbeddings(),
        llm_client=FakeLLM(),
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "thread-a"}}
    events = []
    async for mode, chunk in graph.astream(
        {
            "messages": [
                HumanMessage(content="Explain vector embeddings in simple terms.")
            ]
        },
        config=config,
        stream_mode=["custom", "values"],
    ):
        events.append((mode, chunk))
    assert any(mode == "custom" and chunk["type"] == "token" for mode, chunk in events)
    values = [chunk for mode, chunk in events if mode == "values"][-1]
    assert len(values["messages"]) == 2
    assert values["messages"][-1].additional_kwargs["route"] == "general"


async def test_graph_threads_do_not_share_message_history():
    graph = build_assistant_graph(
        session=object(),
        embedding_provider=FakeEmbeddings(),
        llm_client=FakeLLM(),
        checkpointer=InMemorySaver(),
    )
    thread_prompts = [
        ("owner-one", "First private question."),
        ("owner-two", "Second private question."),
    ]
    for thread, prompt in thread_prompts:
        await graph.ainvoke(
            {"messages": [HumanMessage(content=prompt)]},
            {"configurable": {"thread_id": thread}},
        )
    first = await graph.aget_state({"configurable": {"thread_id": "owner-one"}})
    second = await graph.aget_state({"configurable": {"thread_id": "owner-two"}})
    assert [item.content for item in first.values["messages"]] != [
        item.content for item in second.values["messages"]
    ]
    assert "Second private" not in str(first.values["messages"])


class PlaceholderCitationLLM(FakeLLM):
    async def stream_assistant_response(self, messages):
        yield "## Answer\nNo source material was retrieved."
        yield "\n\n## Observed facts\n* [[source: none]]"
        yield "\n\n## Hypotheses\n* None."


async def test_general_graph_completes_when_model_emits_empty_source_placeholder():
    graph = build_assistant_graph(
        session=object(),
        embedding_provider=FakeEmbeddings(),
        llm_client=PlaceholderCitationLLM(),
        checkpointer=InMemorySaver(),
    )
    events = []
    async for mode, chunk in graph.astream(
        {"messages": [HumanMessage(content="Explain vector embeddings simply.")]},
        config={"configurable": {"thread_id": "empty-sources"}},
        stream_mode=["custom", "values"],
    ):
        events.append((mode, chunk))

    token_text = "".join(
        chunk["text"]
        for mode, chunk in events
        if mode == "custom" and chunk.get("type") == "token"
    )
    values = [chunk for mode, chunk in events if mode == "values"][-1]

    assert "[[source: none]]" not in token_text
    assert values["messages"][-1].type == "ai"
    assert values["messages"][-1].additional_kwargs["citations"] == []


async def test_standalone_greetings_are_local_and_do_not_repeat_evidence():
    graph = build_assistant_graph(
        session=object(),
        embedding_provider=None,
        llm_client=object(),
        checkpointer=InMemorySaver(),
    )

    async def ask(text):
        return await graph.ainvoke(
            {"messages": [HumanMessage(content=text)]},
            {"configurable": {"thread_id": "greetings"}},
        )

    for text in ("Hello, what are my eight features?", "Hi! Is ingestion working?"):
        state = await ask(text)
        assert state["intent"]["route"] == "market"
    for text in ("Hi", "Heyyy!", "hello PulseRisk 👋", "Good morning", "👋"):
        state = await ask(text)
        assert state["intent"]["route"] == "greeting"
        assert "PulseRisk’s AI assistant" in state["assistant_text"]
        assert not state["steps"] and not state["sources"]
        assert state["memory"]["health_tool"] == "get_ingestion_health"
