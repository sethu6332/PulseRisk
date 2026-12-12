"""Safe intent classification with a deterministic fallback."""

import re
from datetime import UTC, datetime, timedelta

from pulserisk.assistant.schemas import AssistantIntent

SYMBOL_RE = re.compile(r"\b([A-Z0-9]{3,12}(?:USDT|USDC|USD))\b", re.IGNORECASE)
INCIDENT_ID_RE = re.compile(r"(?:incident\s*(?:id)?\s*#?|#)(\d+)", re.IGNORECASE)


def deterministic_route(question: str) -> AssistantIntent:
    """Fallback routing never exposes arbitrary tool names or query execution."""
    value = question.strip()
    lowered = value.casefold()
    symbol_match = SYMBOL_RE.search(value)
    symbol = symbol_match.group(1).upper() if symbol_match else "BTCUSDT"
    id_match = INCIDENT_ID_RE.search(value)
    incident_id = int(id_match.group(1)) if id_match else None

    if any(term in lowered for term in ("investigate incident", "incident report", "why did incident", "explain incident")):
        return AssistantIntent(
            route="incident",
            symbol=symbol,
            incident_id=incident_id,
            query=value,
        )
    if any(term in lowered for term in ("approved research", "research paper", "literature", "research document", "microstructure theory")):
        return AssistantIntent(route="research", symbol=symbol, query=value)
    if any(term in lowered for term in ("code", "repository", "repo", "source file", "function", "class ", "component", "module", "implementation", "architecture", "bug", "test", "pulserisk")):
        return AssistantIntent(route="project", symbol=symbol, query=value)

    if any(term in lowered for term in ("alert", "incident", "market analytics", "market stats", "price action", "volatility", "volume", "btc", "eth", "market")):
        if "alert" in lowered:
            tool = "get_alerts"
        elif "compare" in lowered and "incident" in lowered:
            ids = [int(item) for item in re.findall(r"\b\d+\b", value)[:10]]
            tool = "compare_incidents" if len(ids) >= 2 else "get_incidents"
        elif incident_id is not None and "detail" in lowered:
            tool = "get_incident_detail"
        elif any(term in lowered for term in ("analytics", "statistics", "return", "drawdown", "peak")):
            tool = "get_market_analytics"
        else:
            tool = "get_incidents"
        since = None
        if "24h" in lowered or "24 hours" in lowered:
            since = datetime.now(UTC) - timedelta(hours=24)
        elif "7d" in lowered or "7 days" in lowered:
            since = datetime.now(UTC) - timedelta(days=7)
        severity = next(
            (item for item in ("critical", "high", "medium") if item in lowered),
            None,
        )
        status = next(
            (item for item in ("open", "acknowledged", "resolved") if item in lowered),
            None,
        )
        return AssistantIntent(
            route="market",
            market_tool=tool,
            symbol=symbol,
            severity=severity,
            status=status,
            incident_id=incident_id if tool == "get_incident_detail" else None,
            incident_ids=(
                [int(item) for item in re.findall(r"\b\d+\b", value)[:10]]
                if tool == "compare_incidents"
                else []
            ),
            since=since,
            start_time=since,
            end_time=datetime.now(UTC) if since else None,
            query=value,
        )
    return AssistantIntent(route="general", symbol=symbol, query=value)
