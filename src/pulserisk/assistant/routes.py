"""Cookie-isolated API routes for the persistent unified assistant."""

import hashlib
import json
import logging
import os
import secrets
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.assistant.graph import build_assistant_graph
from pulserisk.assistant.locks import conversation_run_locks
from pulserisk.assistant.schemas import AssistantChatRequest, CreateConversationRequest
from pulserisk.assistant.trends import trend_intent
from pulserisk.investigation.llm import GroqChatClient
from pulserisk.retrieval.embeddings import OllamaEmbeddingProvider
from pulserisk.storage.database import get_session
from pulserisk.storage.models import AssistantConversation

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/assistant", tags=["assistant"])
BASELINE_MODE_ENV = "PULSERISK_ASSISTANT_BASELINE_MODE"


def baseline_mode_enabled() -> bool:
    """Return whether direct general-purpose LLM mode is enabled."""
    return os.getenv(BASELINE_MODE_ENV, "false").strip().lower() in {
        "1", "true", "yes", "on"
    }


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
                    "user's questions clearly and accurately. Use conversation "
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
                messages.append({
                    "role": "user" if kind == "human" else "assistant",
                    "content": _message_content(message),
                })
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
SESSION_COOKIE = "assistant_session"


def hash_session_token(token: str) -> str:
    """Store only a SHA-256 hash of the opaque, browser-held session token."""
    if not token or not token.strip():
        raise ValueError("Session token must not be empty.")
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _session_owner(request: Request) -> str:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Create an assistant conversation to establish a private session.",
        )
    return hash_session_token(token)


async def _owned_conversation(
    session: AsyncSession,
    conversation_id: str,
    owner_hash: str,
) -> AssistantConversation:
    try:
        uuid.UUID(conversation_id)
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=404, detail="Conversation not found.") from exc
    conversation = await session.scalar(
        select(AssistantConversation).where(
            AssistantConversation.conversation_id == conversation_id,
            AssistantConversation.owner_session_hash == owner_hash,
        )
    )
    if conversation is None:
        # Do not reveal whether another browser session owns this identifier.
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation


def _checkpointer(request: Request):
    checkpointer = getattr(request.app.state, "assistant_checkpointer", None)
    if checkpointer is None:
        raise HTTPException(
            status_code=503,
            detail="Persistent assistant memory is not initialized.",
        )
    return checkpointer


def _graph(request: Request, session: AsyncSession):
    return build_assistant_graph(
        session=session,
        embedding_provider=OllamaEmbeddingProvider(),
        llm_client=GroqChatClient(),
        checkpointer=_checkpointer(request),
    )


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, default=str)}\n\n"


@router.post("/conversations")
async def create_conversation(
    body: CreateConversationRequest,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    """Create a private conversation and establish an opaque browser session."""
    token = request.cookies.get(SESSION_COOKIE) or secrets.token_urlsafe(32)
    owner_hash = hash_session_token(token)
    now = datetime.now(UTC)
    conversation = AssistantConversation(
        conversation_id=str(uuid.uuid4()),
        owner_session_hash=owner_hash,
        title=(body.title or "New chat").strip()[:120] or "New chat",
        created_at=now,
        updated_at=now,
    )
    session.add(conversation)
    await session.commit()
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
        max_age=60 * 60 * 24 * 30,
    )
    return {
        "baseline_mode": baseline_mode_enabled(),
        "conversation_id": conversation.conversation_id,
        "title": conversation.title,
        "created_at": conversation.created_at,
        "updated_at": conversation.updated_at,
    }


@router.get("/conversations")
async def list_conversations(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    """List only conversations owned by the caller's opaque session cookie."""
    owner_hash = _session_owner(request)
    rows = list(
        (
            await session.scalars(
                select(AssistantConversation)
                .where(AssistantConversation.owner_session_hash == owner_hash)
                .order_by(AssistantConversation.updated_at.desc())
                .limit(100)
            )
        ).all()
    )
    return {
        "baseline_mode": baseline_mode_enabled(),
        "conversations": [
            {
                "conversation_id": item.conversation_id,
                "title": item.title,
                "created_at": item.created_at,
                "updated_at": item.updated_at,
            }
            for item in rows
        ]
    }


@router.get("/conversations/{conversation_id}/messages")
async def get_conversation_messages(
    conversation_id: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    """Read checkpointed messages after verifying conversation ownership."""
    await _owned_conversation(session, conversation_id, _session_owner(request))
    graph = _graph(request, session)
    state = await graph.aget_state(
        {"configurable": {"thread_id": conversation_id}}
    )
    messages = state.values.get("messages", []) if state and state.values else []
    serialized = []
    for message in messages:
        kind = getattr(message, "type", "unknown")
        additional = getattr(message, "additional_kwargs", {}) or {}
        serialized.append(
            {
                "role": "assistant" if kind == "ai" else "user",
                "content": (
                    message.content
                    if isinstance(message.content, str)
                    else json.dumps(message.content, default=str)
                ),
                "route": additional.get("route"),
                "sources": additional.get("sources", []),
                "observed_facts": additional.get("observed_facts", []),
                "hypotheses": additional.get("hypotheses", []),
                "insufficient_evidence": additional.get("insufficient_evidence"),
            }
        )
    return {"conversation_id": conversation_id, "messages": serialized}


@router.post("/chat")
async def assistant_chat(
    body: AssistantChatRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    """Stream one turn and persist its state in the conversation's checkpointer."""
    conversation = await _owned_conversation(
        session, body.conversation_id, _session_owner(request)
    )
    graph = _graph(request, session)
    config = {"configurable": {"thread_id": conversation.conversation_id}}

    async def events():
        final_state = {}
        async with conversation_run_locks.hold(
            conversation.conversation_id
        ):
            if baseline_mode_enabled() and not trend_intent(body.message):
                async for event in _baseline_turn_events(
                    graph, GroqChatClient(), config, conversation, body, session
                ):
                    yield event
                return
            try:
                async for mode, chunk in graph.astream(
                    {"messages": [HumanMessage(content=body.message)]},
                    config=config,
                    stream_mode=["custom", "values"],
                ):
                    if mode == "custom" and isinstance(chunk, dict):
                        if chunk.get("type") == "token":
                            yield _sse("token", {"text": chunk.get("text", "")})
                    elif mode == "values" and isinstance(chunk, dict):
                        final_state = chunk

                assistant_messages = [
                    item for item in final_state.get("messages", [])
                    if getattr(item, "type", "") == "ai"
                ]
                latest = assistant_messages[-1] if assistant_messages else None
                additional = (
                    getattr(latest, "additional_kwargs", {}) if latest else {}
                ) or {}
                sources = additional.get("sources", final_state.get("sources", []))
                # A failed read can expire ORM state during rollback.
                if isinstance(session, AsyncSession):
                    await session.refresh(conversation)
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
                        "route": additional.get("route"),
                        "sources": sources,
                        "observed_facts": additional.get(
                            "observed_facts", final_state.get("observed_facts", [])
                        ),
                        "hypotheses": additional.get(
                            "hypotheses", final_state.get("hypotheses", [])
                        ),
                    },
                )
            except Exception:
                logger.error("assistant_turn_failed")
                await session.rollback()
                # Keep provider bodies, environment values and internals private.
                yield _sse(
                    "error",
                    {
                        "message": (
                            "Assistant request failed. Check API logs and "
                            "provider availability."
                        )
                    },
                )

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
