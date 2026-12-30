"""Explicit offline evaluation control. Never mounted in the application."""

import json
import logging
from datetime import UTC, datetime

from langchain_core.messages import AIMessage, HumanMessage

from pulserisk.assistant.routes import _sse

logger = logging.getLogger(__name__)


def _message_content(message) -> str:
    content = getattr(message, "content", "")
    return content if isinstance(content, str) else json.dumps(content, default=str)


async def _baseline_turn_events(graph, llm_client, config, conversation, body, session):
    """Stream a general Groq response and persist it through the graph checkpointer.

    The graph is used only as the existing conversation checkpoint store. No graph
    node is invoked, so routing, retrieval, tools and evidence validation are skipped.
    """
    try:
        state = await graph.aget_state(config)
        history = state.values.get("messages", []) if state and state.values else []
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a helpful, general-purpose AI assistant. Answer the "
                    "user's questions clearly and accurately. For simple questions, "
                    "answer in one or two sentences. Skip code and checklists "
                    "unless requested. Use conversation "
                    "history when relevant. Do not claim to have accessed live "
                    "information or external systems unless provided in the chat."
                ),
            }
        ]
        for message in history[-20:]:
            kind = getattr(message, "type", "")
            if kind == "ai" and message.additional_kwargs.get("sources"):
                # Do not pass stored forecasts to a later ungrounded chat turn.
                continue
            if kind in {"human", "ai"}:
                messages.append(
                    {
                        "role": "user" if kind == "human" else "assistant",
                        "content": _message_content(message),
                    }
                )
        messages.append({"role": "user", "content": body.message})

        parts = []
        async for token in llm_client.stream_assistant_response(messages):
            if token:
                parts.append(token)
                yield _sse("token", {"text": token})
        answer = "".join(parts).strip()
        if not answer:
            raise RuntimeError("Groq returned an empty assistant response.")

        assistant_message = AIMessage(
            content=answer,
            additional_kwargs={
                "route": "general",
                "sources": [],
                "observed_facts": [],
                "hypotheses": [],
                "baseline_mode": True,
            },
        )
        await graph.aupdate_state(
            config,
            {"messages": [HumanMessage(content=body.message), assistant_message]},
            as_node="answer",
        )
        conversation.updated_at = datetime.now(UTC)
        if conversation.title == "New chat":
            conversation.title = body.message[:117] + (
                "..." if len(body.message) > 120 else ""
            )
        await session.commit()
        yield _sse(
            "complete",
            {
                "conversation_id": conversation.conversation_id,
                "route": "general",
                "sources": [],
                "observed_facts": [],
                "hypotheses": [],
            },
        )
    except Exception:
        await session.rollback()
        logger.error("PulseRisk baseline assistant turn failed.")
        yield _sse(
            "error",
            {
                "message": (
                    "Assistant request failed. Check API logs and "
                    "provider availability."
                )
            },
        )
