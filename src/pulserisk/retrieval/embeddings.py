"""Pluggable local embedding providers for historical knowledge retrieval."""

import math
import os
from collections.abc import Sequence
from typing import Protocol

import httpx

from pulserisk.runtime.retry import run_with_bounded_retries


class EmbeddingProviderError(RuntimeError):
    """Raised when an embedding provider is unavailable or returns invalid data."""


class EmbeddingProvider(Protocol):
    """Interface accepted by retrieval indexing and query services."""

    @property
    def model_name(self) -> str: ...

    async def embed_texts(
        self,
        texts: Sequence[str],
    ) -> list[list[float]]: ...


class OllamaEmbeddingProvider:
    """Generate embeddings using an Ollama model hosted on the local machine."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.base_url = (
            base_url or os.getenv("PULSERISK_OLLAMA_BASE_URL", "http://127.0.0.1:11434")
        ).rstrip("/")
        self._model_name = model or os.getenv(
            "PULSERISK_EMBEDDING_MODEL",
            "nomic-embed-text",
        )
        self.timeout_seconds = timeout_seconds

    @property
    def model_name(self) -> str:
        return self._model_name

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        async def request_once():
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds
            ) as client:
                response = await client.post(
                    f"{self.base_url}/api/embed",
                    json={"model": self.model_name, "input": list(texts)},
                )
                response.raise_for_status()
                return response

        try:
            response = await run_with_bounded_retries(
                request_once,
                max_retries=2,
                backoff_seconds=0.05,
            )
        except httpx.HTTPStatusError as exc:
            response = exc.response
            body = response.text.strip()
            detail = f": {body}" if body else ""
            raise EmbeddingProviderError(
                f"Ollama embedding request failed with HTTP "
                f"{response.status_code}{detail}"
            ) from exc
        except httpx.RequestError as exc:
            raise EmbeddingProviderError(
                f"Local embedding provider at {self.base_url} is unavailable. "
                f"Start Ollama and ensure '{self.model_name}' is installed."
            ) from exc

        try:
            payload = response.json()
        except (TypeError, ValueError) as exc:
            raise EmbeddingProviderError(
                "Embedding provider returned invalid JSON."
            ) from exc
        if not isinstance(payload, dict):
            raise EmbeddingProviderError(
                "Embedding provider returned an unexpected response shape."
            )
        embeddings = payload.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            raise EmbeddingProviderError(
                "Embedding provider returned an unexpected response shape."
            )

        validated: list[list[float]] = []
        for vector in embeddings:
            if not isinstance(vector, list) or not vector:
                raise EmbeddingProviderError("Embedding vector is empty or invalid.")
            try:
                values = [float(item) for item in vector]
            except (TypeError, ValueError, OverflowError) as exc:
                raise EmbeddingProviderError(
                    "Embedding vector contains a non-numeric value."
                ) from exc
            if not all(math.isfinite(item) for item in values):
                raise EmbeddingProviderError(
                    "Embedding vector contains non-finite values."
                )
            validated.append(values)

        dimensions = {len(vector) for vector in validated}
        if len(dimensions) != 1:
            raise EmbeddingProviderError(
                "Embedding provider returned inconsistent vector dimensions."
            )
        return validated


def validate_embedding(vector: Sequence[float]) -> list[float]:
    """Normalize provider vectors to finite JSON-serializable floats."""
    values = [float(item) for item in vector]
    if not values or not all(math.isfinite(item) for item in values):
        raise EmbeddingProviderError("Embedding vector is empty or non-finite.")
    return values
