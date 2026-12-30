"""Small, configurable Groq chat-completions client for investigation reports."""

import json
import os
from datetime import UTC, datetime
from typing import Any

import httpx
from dotenv import load_dotenv

from pulserisk.config import PROJECT_ROOT, get_secret_value
from pulserisk.investigation.schemas import InvestigationDraft
from pulserisk.runtime.retry import run_with_bounded_retries

# Load repository configuration once at module import. Avoid reloading .env for
# every client instance so an explicitly cleared environment stays cleared.
load_dotenv(PROJECT_ROOT / ".env", override=False)


class GroqConfigurationError(RuntimeError):
    """Raised when required Groq environment configuration is missing."""


class GroqProviderError(RuntimeError):
    """Raised for Groq transport, response, or structured-output failures."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code


def compact_report_evidence(package: dict[str, Any]) -> dict[str, Any]:
    """Keep incident, alerts, SQL aggregates and history in large prompts."""
    if len(json.dumps(package, separators=(",", ":"))) <= 16000:
        return package
    series = {"market_features", "model_scores", "finalized_candles"}
    compact = {k: v for k, v in package.items() if k not in series}
    compact["scope"] = (
        "Individual candles, feature rows and model scores are omitted. "
        "Use incident and alert snapshots and SQL analytics only for current "
        "market facts. Disclose when the question needs omitted observations."
    )
    compact["source_registry"] = [
        {k: source[k] for k in ("source_ref", "source_type", "record_id")}
        for source in package["source_registry"]
        if source["source_type"] not in {"candle", "feature", "model_score"}
    ]
    return compact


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
            api_key if api_key is not None else get_secret_value("GROQ_API_KEY")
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
        self.last_usage: dict[str, int] | None = None

    async def _post_with_retries(
        self,
        *,
        headers: dict[str, str],
        body: dict[str, Any],
    ):
        async def request_once():
            if self.http_client is not None:
                response = await self.http_client.post(
                    self.endpoint,
                    headers=headers,
                    json=body,
                    timeout=self.timeout_seconds,
                )
            else:
                async with httpx.AsyncClient(
                    timeout=self.timeout_seconds
                ) as client:
                    response = await client.post(
                        self.endpoint,
                        headers=headers,
                        json=body,
                    )
            if not response.is_success:
                raise GroqProviderError(
                    "Groq request failed with HTTP "
                    f"{response.status_code}.",
                    status_code=response.status_code,
                )
            return response

        return await run_with_bounded_retries(
            request_once,
            max_retries=2,
            backoff_seconds=0.05,
        )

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

        self.last_usage = None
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
            "evidence_package": compact_report_evidence(evidence_package),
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
            response = await self._post_with_retries(headers=headers, body=body)
            payload = response.json()
            usage = payload.get("usage")
            if isinstance(usage, dict):
                self.last_usage = {
                    key: value
                    for key, value in usage.items()
                    if key in {"prompt_tokens", "completion_tokens", "total_tokens"}
                    and isinstance(value, int)
                    and not isinstance(value, bool)
                    and value >= 0
                }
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

    async def route_assistant_question(self, question: str):
        """Classify an assistant request into a strict, allowlisted intent."""
        if not self.api_key:
            raise GroqConfigurationError(
                "GROQ_API_KEY is not configured. Add it to the repository-root .env."
            )
        from pulserisk.assistant.operations import IDENTITY
        from pulserisk.assistant.schemas import AssistantIntent

        prompt = (
            IDENTITY + "Map meaning, synonyms and typos to approved tools. "
            "Worker liveness requires the corresponding health tool. Use "
            "get_pipeline_health for multiple stages, get_forecasting_health "
            "for prediction availability, get_direction for future states and "
            "get_trend for current state and survival. For live facts never use "
            "general. Return one JSON object "
            "matching this schema exactly: " + json.dumps(
                AssistantIntent.model_json_schema(), separators=(",", ":")
            ) + ". Routes are general, project, market, incident, research. Market "
            "tools are listed in the schema. Set include_project, include_research "
            "and additional_tools for cross-domain requests. Use get_alerts with "
            "alert_ids for individual alerts, get_overview for live price. "
            "Omit irrelevant fields. Never infer IDs. Concept definitions are general. "
            f"Current UTC time {datetime.now(UTC).isoformat()}. Use tools for market "
            "questions. Never output SQL, code, arbitrary tools or extra fields. "
            "Use UTC timezone-aware ISO 8601 timestamps. For incident investigations, "
            "set incident_id only when a clear ID is present; otherwise leave null. "
            "For comparisons, provide between two and ten explicit IDs. General "
            "questions have route=general. Project code questions have route=project. "
            "Approved-document questions have route=research."
        )
        body = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": question},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        try:
            response = await self._post_with_retries(headers=headers, body=body)
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
            return AssistantIntent.model_validate_json(content)
        except GroqProviderError:
            raise
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise GroqProviderError(
                "Groq request routing failed. Check provider availability "
                "and GROQ_MODEL."
            ) from exc

    async def stream_assistant_response(self, messages):
        """Stream plain-text assistant response tokens from Groq SSE."""
        if not self.api_key:
            raise GroqConfigurationError(
                "GROQ_API_KEY is not configured. Add it to the repository-root .env."
            )
        body = {
            "model": self.model,
            "temperature": 0.2,
            "stream": True,
            "messages": messages,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        async def read_stream(client):
            async with client.stream(
                "POST", self.endpoint, headers=headers, json=body,
                timeout=self.timeout_seconds,
            ) as response:
                if not response.is_success:
                    raise GroqProviderError(
                        "Groq assistant request failed with HTTP "
                        f"{response.status_code}."
                    )
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload_text = line[5:].strip()
                    if payload_text == "[DONE]":
                        break
                    try:
                        payload = json.loads(payload_text)
                        choice = payload["choices"][0]
                        token = choice.get("delta", {}).get("content")
                    except (
                        json.JSONDecodeError,
                        KeyError,
                        IndexError,
                        TypeError,
                    ) as exc:
                        raise GroqProviderError(
                            "Groq returned an invalid streaming response."
                        ) from exc
                    if isinstance(token, str) and token:
                        yield token

        try:
            if self.http_client is not None:
                async for token in read_stream(self.http_client):
                    yield token
            else:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    async for token in read_stream(client):
                        yield token
        except GroqProviderError:
            raise
        except httpx.HTTPError as exc:
            raise GroqProviderError(
                "Groq assistant streaming failed. Check provider availability."
            ) from exc
