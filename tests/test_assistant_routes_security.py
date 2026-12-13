"""Security and session-isolation tests for the persistent assistant routes."""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from pulserisk.assistant.routes import (
    SESSION_COOKIE,
    _checkpointer,
    _owned_conversation,
    _session_owner,
    hash_session_token,
)


def request_with_cookie(token: str | None) -> Request:
    headers = []
    if token is not None:
        headers.append((b"cookie", f"{SESSION_COOKIE}={token}".encode("ascii")))
    return Request({
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/assistant/conversations",
        "raw_path": b"/api/assistant/conversations",
        "query_string": b"",
        "headers": headers,
        "server": ("testserver", 80),
        "client": ("testclient", 12345),
    })


def test_session_token_is_hashed_and_isolates_browser_sessions():
    first = _session_owner(request_with_cookie("opaque-session-one"))
    second = _session_owner(request_with_cookie("opaque-session-two"))

    assert first == hash_session_token("opaque-session-one")
    assert second == hash_session_token("opaque-session-two")
    assert first != second
    assert "opaque-session-one" not in first


def test_missing_session_cookie_is_unauthorized():
    with pytest.raises(HTTPException) as error:
        _session_owner(request_with_cookie(None))

    assert error.value.status_code == 401


def test_invalid_session_token_is_rejected():
    with pytest.raises(ValueError, match="must not be empty"):
        hash_session_token("  ")


async def test_conversation_owned_by_another_session_is_not_found():
    class FakeSession:
        statement = None

        async def scalar(self, statement):
            self.statement = statement
            return None

    session = FakeSession()
    conversation_id = str(uuid.uuid4())

    with pytest.raises(HTTPException) as error:
        await _owned_conversation(session, conversation_id, "different-owner")

    assert error.value.status_code == 404
    assert session.statement is not None
    sql = str(session.statement)
    assert "assistant_conversations.owner_session_hash" in sql
    assert "assistant_conversations.conversation_id" in sql


async def test_invalid_conversation_id_is_not_queried():
    class FakeSession:
        called = False

        async def scalar(self, statement):
            self.called = True
            return None

    session = FakeSession()

    with pytest.raises(HTTPException) as error:
        await _owned_conversation(session, "not-a-uuid", "owner")

    assert error.value.status_code == 404
    assert session.called is False


def test_missing_persistent_checkpointer_returns_service_unavailable():
    class App:
        class State:
            assistant_checkpointer = None

        state = State()

    class AppRequest:
        app = App()

    with pytest.raises(HTTPException) as error:
        _checkpointer(AppRequest())

    assert error.value.status_code == 503
