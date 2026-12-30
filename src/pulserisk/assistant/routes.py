"""Cookie-isolated API routes for the persistent unified assistant."""

import hashlib
import json
import logging
import secrets
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage
from sqlalchemy import column, delete, select, table
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.assistant.graph import build_assistant_graph
from pulserisk.assistant.locks import conversation_run_locks
from pulserisk.assistant.schemas import AssistantChatRequest, CreateConversationRequest
from pulserisk.investigation.llm import GroqChatClient
from pulserisk.retrieval.embeddings import OllamaEmbeddingProvider
from pulserisk.storage.database import get_session
from pulserisk.storage.models import AssistantConversation

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/assistant", tags=["assistant"])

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
    *,
    writing: bool = False,
) -> AssistantConversation:
    try:
        uuid.UUID(conversation_id)
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=404, detail="Conversation not found.") from exc
    statement = select(AssistantConversation).where(
        AssistantConversation.conversation_id == conversation_id,
        AssistantConversation.owner_session_hash == owner_hash,
    )
    # A session-wide clear waits for in-flight writes to their own thread.
    if writing:
        statement = statement.with_for_update()
    conversation = await session.scalar(statement)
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
        controller=getattr(request.app.state, "monitoring_controller", None),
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
        "baseline_mode": False,
        "conversation_id": conversation.conversation_id,
        "title": conversation.title,
        "created_at": conversation.created_at,
        "updated_at": conversation.updated_at,
    }


@router.delete("/conversations")
async def clear_conversations(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    """Atomically remove only this browser's conversations and LangGraph memory."""
    owner = _session_owner(request)
    async with session.begin():
        ids = (
            await session.scalars(
                delete(AssistantConversation)
                .where(AssistantConversation.owner_session_hash == owner)
                .returning(AssistantConversation.conversation_id)
            )
        ).all()
        # The saver uses a separate connection. Delete the same three sets of
        # rows here so a failure rolls back the conversation deletion too.
        if ids:
            for name in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                records = table(name, column("thread_id"))
                await session.execute(
                    delete(records).where(records.c.thread_id.in_(ids))
                )
    return {"deleted": len(ids)}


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
        "baseline_mode": False,
        "conversations": [
            {
                "conversation_id": item.conversation_id,
                "title": item.title,
                "created_at": item.created_at,
                "updated_at": item.updated_at,
            }
            for item in rows
        ],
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
    state = await graph.aget_state({"configurable": {"thread_id": conversation_id}})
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
    try:
        conversation = await _owned_conversation(
            session, body.conversation_id, _session_owner(request), writing=True
        )
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Conversation storage unavailable. No live checks ran.",
        ) from exc
    graph = _graph(request, session)
    config = {"configurable": {"thread_id": conversation.conversation_id}}

    async def events():
        final_state = {}
        async with conversation_run_locks.hold(conversation.conversation_id):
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
                    item
                    for item in final_state.get("messages", [])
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
                            "Assistant request failed. Evidence unavailable. "
                            "No result confirmed."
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
