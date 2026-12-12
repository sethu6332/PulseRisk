from pulserisk.assistant.routes import hash_session_token


def test_conversation_session_tokens_are_isolated_and_not_stored_plaintext():
    first = hash_session_token("browser-session-one")
    second = hash_session_token("browser-session-two")
    assert first != second
    assert first != "browser-session-one"
    assert len(first) == 64


def test_empty_session_token_is_rejected():
    import pytest

    with pytest.raises(ValueError):
        hash_session_token("")


async def test_conversation_lookup_hides_other_browser_sessions():
    import pytest
    from fastapi import HTTPException

    from pulserisk.assistant.routes import _owned_conversation

    class ForeignSession:
        async def scalar(self, statement):
            self.statement = statement
            return None

    with pytest.raises(HTTPException) as error:
        await _owned_conversation(
            ForeignSession(),
            "b1f06d43-4ca7-4895-8a15-bd7d12b9ed4b",
            hash_session_token("different-browser-session"),
        )
    assert error.value.status_code == 404
