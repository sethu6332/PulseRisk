import pytest

from pulserisk.investigation.llm import (
    GroqChatClient,
    GroqConfigurationError,
)


@pytest.mark.asyncio
async def test_explicit_empty_key_disables_environment_fallback(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "environment-secret")
    client = GroqChatClient(api_key="")

    assert client.api_key is None
    with pytest.raises(GroqConfigurationError, match="GROQ_API_KEY"):
        await client.generate_report(
            question="What happened?",
            evidence_package={},
        )


@pytest.mark.asyncio
async def test_missing_key_fails_before_any_provider_operation(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "")
    client = GroqChatClient(api_key="   ")

    with pytest.raises(GroqConfigurationError, match="GROQ_API_KEY"):
        await client.generate_report(
            question="What happened?",
            evidence_package={},
        )

    with pytest.raises(GroqConfigurationError, match="GROQ_API_KEY"):
        await client.route_assistant_question("What happened?")

    with pytest.raises(GroqConfigurationError, match="GROQ_API_KEY"):
        async for _token in client.stream_assistant_response(
            [{"role": "user", "content": "Hello"}]
        ):
            pass

@pytest.mark.asyncio
async def test_cleared_environment_is_not_reloaded_from_dotenv(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    client = GroqChatClient()

    assert client.api_key is None
    with pytest.raises(GroqConfigurationError, match="GROQ_API_KEY"):
        await client.generate_report(
            question="What happened?",
            evidence_package={},
        )
