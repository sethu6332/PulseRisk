"""Safe intent classification with a deterministic fallback."""

import re
from datetime import UTC, datetime, timedelta

from pulserisk.assistant.schemas import AssistantIntent

SYMBOL_RE = re.compile(r"\b([A-Z0-9]{3,12}(?:USDT|USDC|USD))\b", re.IGNORECASE)
INCIDENT_ID_RE = re.compile(r"(?:incident\s*(?:id)?\s*#?|#)(\d+)", re.IGNORECASE)

INCIDENT_TERMS = (
    "investigate incident",
    "incident report",
    "why did incident",
    "explain incident",
)
RESEARCH_TERMS = (
    "approved research",
    "research paper",
    "literature",
    "research document",
    "microstructure theory",
)
PROJECT_TERMS = (
    "code",
    "repository",
    "repo",
    "source file",
    "function",
    "class ",
    "component",
    "module",
    "implementation",
    "architecture",
    "bug",
    "test",
    "pulserisk",
)
MARKET_TERMS = (
    "alert",
    "incident",
    "market analytics",
    "market stats",
    "price action",
    "volatility",
    "volume",
    "btc",
    "eth",
    "market",
)


def deterministic_route(question: str) -> AssistantIntent:
    """Fallback routing never exposes arbitrary tool names or query execution."""
    value = question.strip()
    lowered = value.casefold()
    symbol_match = SYMBOL_RE.search(value)
    symbol = symbol_match.group(1).upper() if symbol_match else "BTCUSDT"
    id_match = INCIDENT_ID_RE.search(value)
    incident_id = int(id_match[1]) if id_match else None
    if incident_id is not None and not 0 < incident_id < 2**63:
        incident_id = None

    if any(term in lowered for term in INCIDENT_TERMS):
        return AssistantIntent(
            route="incident",
            symbol=symbol,
            incident_id=incident_id,
            query=value,
        )
    if any(term in lowered for term in RESEARCH_TERMS):
        return AssistantIntent(route="research", symbol=symbol, query=value)
    if any(re.search(r"\b" + re.escape(term), lowered) for term in PROJECT_TERMS):
        return AssistantIntent(route="project", symbol=symbol, query=value)

    if any(re.search(r"\b" + re.escape(term), lowered) for term in MARKET_TERMS):
        if "alert" in lowered:
            tool = "get_alerts"
        elif "compare" in lowered and "incident" in lowered:
            ids = [int(item) for item in re.findall(r"\b\d+\b", value)[:10]]
            tool = "compare_incidents" if len(ids) >= 2 else "get_incidents"
        elif incident_id is not None and "detail" in lowered:
            tool = "get_incident_detail"
        elif any(
            term in lowered
            for term in ("analytics", "statistics", "return", "drawdown", "peak")
        ):
            tool = "get_market_analytics"
        else:
            tool = "get_incidents"

        severity = next(
            (item for item in ("critical", "high", "medium") if item in lowered),
            None,
        )
        status = next(
            (
                item
                for item in ("open", "acknowledged", "resolved")
                if item in lowered
            ),
            None,
        )
        since = None
        if "24h" in lowered or "24 hours" in lowered:
            since = datetime.now(UTC) - timedelta(hours=24)
        elif "7d" in lowered or "7 days" in lowered:
            since = datetime.now(UTC) - timedelta(days=7)

        return AssistantIntent(
            route="market",
            market_tool=tool,
            symbol=symbol,
            severity=severity,
            status=status,
            incident_id=incident_id if tool == "get_incident_detail" else None,
            incident_ids=(
                [
                    int(item)
                    for item in re.findall(r"\b\d+\b", value)[:10]
                ]
                if tool == "compare_incidents"
                else []
            ),
            since=since,
            start_time=since,
            end_time=datetime.now(UTC) if since else None,
            query=value,
        )

    return AssistantIntent(route="general", symbol=symbol, query=value)


def prefer_explicit_route(
    question: str,
    model_intent: AssistantIntent,
) -> AssistantIntent:
    """Prefer an explicit route when the model chooses the generic route."""
    explicit_intent = deterministic_route(question)
    if model_intent.route == "general" and explicit_intent.route != "general":
        return explicit_intent
    return model_intent


def is_greeting(question: str) -> bool:
    """Only standalone greetings qualify. A question after hello still gets tools."""
    text = re.sub(r"[^\w]+", " ", question.casefold()).strip()
    return bool(
        question.strip().startswith("👋") and not text
        or re.fullmatch(
            r"(?:hi+|hey+|he+l+o+|hii+|hiya|howdy|yo+|greetings|namaste|"
            r"good (?:morning|afternoon|evening|day))"
            r"(?: (?:there|pulse ?risk|bot|assistant|ai|team|buddy|everyone))*"
            r"(?: how (?:are you|are u|s it going))?",
            text,
        )
    )
