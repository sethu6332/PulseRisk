"""Small, configurable Groq chat-completions client for investigation reports."""

import json
import os
from typing import Any

import httpx
from dotenv import load_dotenv

from pulserisk.config import PROJECT_ROOT
from pulserisk.investigation.schemas import InvestigationDraft

# Load repository configuration once at module import. Avoid reloading .env for
# every client instance so an explicitly cleared environment stays cleared.
load_dotenv(PROJECT_ROOT / ".env", override=False)


class GroqConfigurationError(RuntimeError):
    """Raised when required Groq environment configuration is missing."""


class GroqProviderError(RuntimeError):
    """Raised for Groq transport, response, or structured-output failures."""


class GroqChatClient:
    """Direct Groq REST client; no LangChain chat-model wrapper is used."""

    endpoint = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 60.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        configured_api_key = (
            api_key if api_key is not None else os.getenv("GROQ_API_KEY")
        )
        self.api_key = (
            configured_api_key.strip()
            if configured_api_key and configured_api_key.strip()
            else None
        )
        self.model = model or os.getenv(
            "GROQ_MODEL",
            "openai/gpt-oss-120b",
        )
        self.timeout_seconds = timeout_seconds
        self.http_client = http_client

    async def generate_report(
        self,
        *,
        question: str,
        evidence_package: dict[str, Any],
    ) -> InvestigationDraft:
        if not self.api_key:
            raise GroqConfigurationError(
                "GROQ_API_KEY is not configured. Add it to the repository-root .env."
            )

        system_prompt = (
            "You are PulseRisk's controlled market incident investigation analyst. "
            "Use ONLY the supplied evidence package. PostgreSQL records are the sole "
            "authority for market facts. Historical incident summaries and approved "
            "research documents are contextual sources, not substitutes for exact "
            "market records. Never invent, calculate, correct, or restate numerical "
            "market facts: do not output digits, prices, volumes, percentages, "
            "timestamps, thresholds, anomaly scores, counts, IDs, or rankings in "
            "narrative text. Those values are presented separately from database "
            "records. Every statement must cite one or more source_refs copied "
            "verbatim from source_registry. Do not invent or alter source references. "
            "Separate historical comparison from hypothesis. A hypothesis is not an "
            "observed fact and must use cautious language. Do not claim causation, "
            "news catalysts, manipulation, or future price direction unless the "
            "provided sources directly establish it. State uncertainty and evidence "
            "gaps. If no suitable historical incident exists, return an empty "
            "historical_comparisons list and explain the missing comparison evidence "
            "in limitations. Return exactly one JSON object matching the requested "
            "schema; no Markdown fences or extra keys."
        )
        user_payload = {
            "question": question,
            "response_schema": InvestigationDraft.model_json_schema(),
            "evidence_package": evidence_package,
        }
        body = {
            "model": self.model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": json.dumps(user_payload, separators=(",", ":")),
                },
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            if self.http_client is not None:
                response = await self.http_client.post(
                    self.endpoint,
                    headers=headers,
                    json=body,
                    timeout=self.timeout_seconds,
                )
            else:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    response = await client.post(
                        self.endpoint,
                        headers=headers,
                        json=body,
                    )
            if not response.is_success:
                raise GroqProviderError(
                    "Groq investigation request failed with HTTP "
                    f"{response.status_code}."
                )
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise GroqProviderError(
                    "Groq returned an empty investigation response."
                )
            return InvestigationDraft.model_validate_json(content)
        except GroqProviderError:
            raise
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            # Never include request headers, response bodies, or credentials.
            raise GroqProviderError(
                "Groq investigation generation failed. Check provider availability "
                "and the configured GROQ_MODEL."
            ) from exc
