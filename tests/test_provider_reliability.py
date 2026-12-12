"""Provider failure regression tests with deterministic HTTP fakes."""

from __future__ import annotations

import httpx
import pytest

from pulserisk.investigation.llm import (
    GroqChatClient,
    GroqConfigurationError,
    GroqProviderError,
)
from pulserisk.retrieval.embeddings import (
    EmbeddingProviderError,
    OllamaEmbeddingProvider,
)


class FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None):
        self.status_code = status_code
        self.payload = payload or {}

    @property
    def is_success(self) -> bool:
        return 200 <= self.status_code < 300

    def json(self):
        return self.payload


class FakeGroqClient:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = 0
        self.last_headers = None

    async def post(self, url, *, headers, json, timeout):
        self.calls += 1
        self.last_headers = headers
        if self.error is not None:
            raise self.error
        return self.response


@pytest.mark.parametrize("status_code", [401, 429, 500, 502, 503])
async def test_groq_http_status_errors_are_not_hidden(status_code: int):
    fake = FakeGroqClient(
        response=FakeResponse(status_code, {"error": "private provider body"})
    )
    client = GroqChatClient(api_key="test-provider-secret", http_client=fake)

    with pytest.raises(GroqProviderError, match=f"HTTP {status_code}") as error:
        await client.generate_report(
            question="Investigate this incident.",
            evidence_package={},
        )

    expected_calls = 3 if status_code in {429, 500, 502, 503} else 1
    assert fake.calls == expected_calls
    assert "private provider body" not in str(error.value)
    assert "test-provider-secret" not in str(error.value)


async def test_groq_missing_key_fails_before_network_request():
    fake = FakeGroqClient(response=FakeResponse(200))
    client = GroqChatClient(api_key="", http_client=fake)

    with pytest.raises(GroqConfigurationError, match="GROQ_API_KEY"):
        await client.generate_report(question="Investigate.", evidence_package={})

    assert fake.calls == 0


async def test_groq_connection_failure_preserves_provider_error_category():
    request = httpx.Request("POST", GroqChatClient.endpoint)
    fake = FakeGroqClient(error=httpx.ConnectError("offline", request=request))
    client = GroqChatClient(api_key="test-provider-secret", http_client=fake)

    with pytest.raises(GroqProviderError, match="generation failed"):
        await client.generate_report(question="Investigate.", evidence_package={})

    assert fake.calls == 3


async def test_groq_malformed_success_payload_is_reported_as_provider_error():
    fake = FakeGroqClient(response=FakeResponse(200, {"choices": []}))
    client = GroqChatClient(api_key="test-provider-secret", http_client=fake)

    with pytest.raises(GroqProviderError, match="generation failed"):
        await client.generate_report(question="Investigate.", evidence_package={})


async def test_ollama_missing_model_http_error_is_not_called_service_unavailable(
    monkeypatch,
):
    class FakeAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, json):
            request = httpx.Request("POST", url)
            response = httpx.Response(
                404,
                text='{"error":"model not found"}',
                request=request,
            )
            response.raise_for_status()
            return response

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    provider = OllamaEmbeddingProvider(model="missing-embedding-model")

    with pytest.raises(EmbeddingProviderError) as error:
        await provider.embed_texts(["test"])

    assert "HTTP 404" in str(error.value)
    assert "model not found" in str(error.value)
    assert "unavailable" not in str(error.value).lower()

@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError(
            "Ollama is down",
            request=httpx.Request("POST", "http://ollama"),
        ),
        httpx.ReadTimeout(
            "Ollama request timed out",
            request=httpx.Request("POST", "http://ollama"),
        ),
    ],
)
async def test_ollama_transport_and_timeout_errors_are_classified(
    monkeypatch,
    error,
):
    attempts = 0

    class RaisingAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, json):
            nonlocal attempts
            attempts += 1
            raise error

    monkeypatch.setattr(httpx, "AsyncClient", RaisingAsyncClient)
    provider = OllamaEmbeddingProvider(model="nomic-embed-text")

    with pytest.raises(EmbeddingProviderError, match="unavailable"):
        await provider.embed_texts(["safe input"])
    assert attempts == 3


def ollama_response(**kwargs):
    return httpx.Response(
        200,
        request=httpx.Request("POST", "http://ollama/api/embed"),
        **kwargs,
    )


@pytest.mark.parametrize(
    ("response", "inputs"),
    [
        (ollama_response(text="not-json"), ["one"]),
        (
            ollama_response(json={"embeddings": "not-a-vector-list"}),
            ["one"],
        ),
        (
            ollama_response(json={"embeddings": [[0.1, "not-a-number"]]}),
            ["one"],
        ),
        (
            ollama_response(json={"embeddings": [[0.1], [0.2, 0.3]]}),
            ["one", "two"],
        ),
    ],
)
async def test_ollama_rejects_malformed_or_inconsistent_embedding_vectors(
    monkeypatch,
    response,
    inputs,
):
    class FakeAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, json):
            return response

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    provider = OllamaEmbeddingProvider(model="nomic-embed-text")

    with pytest.raises(EmbeddingProviderError):
        await provider.embed_texts(inputs)


async def test_groq_timeout_is_reported_without_leaking_request_secrets():
    request = httpx.Request("POST", GroqChatClient.endpoint)
    fake = FakeGroqClient(error=httpx.ReadTimeout("timed out", request=request))
    client = GroqChatClient(api_key="test-provider-secret", http_client=fake)

    with pytest.raises(GroqProviderError, match="generation failed") as error:
        await client.generate_report(
            question="Investigate a verified incident.",
            evidence_package={},
        )

    assert "test-provider-secret" not in str(error.value)

async def test_groq_client_captures_only_numeric_token_usage():
    from json import dumps

    valid_draft = {
        "summary": {
            "text": "The documented incident is unusual.",
            "source_refs": ["incident:42"],
        }
    }
    fake = FakeGroqClient(response=FakeResponse(
        200,
        {
            "choices": [{"message": {"content": dumps(valid_draft)}}],
            "usage": {
                "prompt_tokens": 120,
                "completion_tokens": 35,
                "total_tokens": 155,
                "provider_internal_field": "must-not-be-copied",
            },
        },
    ))
    client = GroqChatClient(api_key="test-provider-secret", http_client=fake)

    result = await client.generate_report(
        question="Explain the verified incident.",
        evidence_package={"source_registry": [{"source_ref": "incident:42"}]},
    )

    assert result.summary.source_refs == ["incident:42"]
    assert client.last_usage == {
        "prompt_tokens": 120,
        "completion_tokens": 35,
        "total_tokens": 155,
    }

@pytest.mark.parametrize("status_code", [400, 404, 429, 503])
async def test_ollama_http_status_retry_policy(monkeypatch, status_code):
    attempts = 0

    class FakeAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, json):
            nonlocal attempts
            attempts += 1
            response = httpx.Response(
                status_code,
                text='{"error":"controlled provider failure"}',
                request=httpx.Request("POST", url),
            )
            response.raise_for_status()
            return response

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    provider = OllamaEmbeddingProvider(model="nomic-embed-text")

    with pytest.raises(EmbeddingProviderError):
        await provider.embed_texts(["safe input"])

    assert attempts == (3 if status_code in {429, 503} else 1)


async def test_groq_transient_status_recovers_with_bounded_retry():
    class RecoveringGroqClient(FakeGroqClient):
        async def post(self, url, *, headers, json, timeout):
            self.calls += 1
            if self.calls < 2:
                return FakeResponse(503, {"error": "temporary"})
            return FakeResponse(
                200,
                {
                    "choices": [{
                        "message": {
                            "content": (
                                '{"summary":{"text":"Evidence reviewed.",'
                                '"source_refs":["incident:42"]}}'
                            )
                        }
                    }],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 5},
                },
            )

    fake = RecoveringGroqClient()
    client = GroqChatClient(api_key="test-provider-secret", http_client=fake)
    result = await client.generate_report(
        question="Summarize.",
        evidence_package={"source_registry": [{"source_ref": "incident:42"}]},
    )
    assert result.summary.source_refs == ["incident:42"]
    assert fake.calls == 2
