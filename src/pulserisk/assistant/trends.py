"""Local, evidence-only trend routing and rendering, including baseline chats."""

import re

from pulserisk.assistant.router import SYMBOL_RE
from pulserisk.assistant.schemas import AssistantIntent


def trend_intent(question):
    q = question.casefold()
    if re.search(
        r"\b(code|architecture|implementation|research|alerts?|incidents?|repository)\b",
        q,
    ):
        return None
    symbol = SYMBOL_RE.search(q)
    if not re.search(
        r"\b(trends?|uptrend|downtrend|sideways|trendline)\b|"
        r"\b(continue[sd]?|continuation|surviv\w*)\b.*\b(minutes?|mins?|5m|15m)\b|"
        r"\b(is it weakening|how long has it lasted)\b",
        q,
    ):
        return None
    history = re.search(
        r"\b(completed|previous|past|ended)\b|last (?:five|5) trends", q
    )
    return AssistantIntent(
        route="market",
        market_tool="get_trend_history" if history else "get_trend",
        symbol=symbol[1] if symbol else "BTCUSDT",
        limit=5,
    )


def trend_report(data):
    if "episodes" in data:
        return [
            f"- {e['regime']} · {e['started_at']} to {e['ended_at']} "
            f"({e['duration_minutes']} minutes)"
            for e in data["episodes"]
        ] or ["No completed directional episodes are stored."]
    if data["status"] != "ready":
        return [
            f"Current trend unavailable ({data['status'].replace('_', ' ')}). "
            f"Last finalized close · {data.get('as_of', 'unavailable')}."
        ]
    lines = [
        f"{data['regime']} at {data['as_of']}, observed since {data['started_at']} "
        f"({data['elapsed_minutes']} minutes elapsed)."
    ]
    if data["regime"] == "SIDEWAYS":
        return lines + [
            "No directional trend is active. Continuation estimates are unavailable."
        ]
    delta = data["strength_change"]
    if delta is not None:
        change = (
            "weakened"
            if delta < 0
            else "strengthened"
            if delta > 0
            else "was unchanged"
        )
        lines.append(
            f"The trend {change} over the last finalized minute "
            f"({delta:+.3f}, now {data['strength']:.3f})."
        )
    else:
        lines.append("No earlier reading in this trend to compare yet.")
    pred = data["prediction"]
    if pred:
        for h in pred["horizons"]:
            lines.append(
                f"- {h['minutes']} minutes · {h['continuation']:.1%} continuation, "
                f"{h['ending']:.1%} ending."
            )
        lines.append(f"Estimated median remaining duration {pred['median_range']}.")
    else:
        lines.append("No eligible forecast is available for this minute.")
    return lines + ["A trend can end by moving sideways or reversing direction."]
