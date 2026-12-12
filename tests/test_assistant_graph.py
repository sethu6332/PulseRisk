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
                HumanMessage(
                    content="Explain vector embeddings in simple terms."
                )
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
