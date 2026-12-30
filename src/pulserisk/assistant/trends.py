"""Local, evidence-only trend routing and rendering, for the unified chat graph."""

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
    accuracy = re.search(r"accurac|accurate|performance|correct|hit rate", q)
    directional = re.search(
        r"\bdirection(?:al)?\b|\bfuture (?:market )?state\b|"
        r"\b(?:uptrend|downtrend|sideways)\b.*\b(?:transition|become|turn|switch|"
        r"in \d|next|probabilit|chance|likely)|"
        r"\b(?:probabilit\w*|chance|likely|expect\w*|forecast\w*|predict\w*|will)"
        r"\b.*\b(?:uptrend|downtrend|sideways)\b",
        q,
    )
    if re.search(r"\b(continue|survive|last|hold)\b", q) and "direction" not in q:
        directional = None
    future = re.search(r"\b(next|ahead|in|forecast|predict\w*|future)\b", q)
    horizon = re.search(r"\b(\d+|five|fifteen)[ -]?(?:m|min(?:ute)?s?)\b", q)
    if (
        future
        and horizon
        and re.search(r"trend|direction|forecast|predict", q)
        and not re.search(r"continu|surviv|hold|\bend|last", q)
    ):
        directional = True
    if directional or (accuracy and "forecast" in q):
        return AssistantIntent(
            route="market",
            market_tool="get_direction_accuracy" if accuracy else "get_direction",
            symbol=symbol[1] if symbol else "BTCUSDT",
            query={"five": "5", "fifteen": "15"}.get(horizon[1], horizon[1])
            if horizon
            else None,
        )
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


def direction_report(data, tool, horizon=None):
    if tool == "get_direction_accuracy":
        lines = []
        for r in data["live"]:
            n = r["count"]
            if not n:
                lines.append(f"No settled live forecasts for {r['minutes']} minutes.")
                continue
            changes = (
                f"Identified {r['correct_changes']} of {r['changes']} changes."
                if r["changes"]
                else "No observed changes."
            )
            lines.append(
                f"- {r['minutes']} minutes · {r['correct']}/{n} correct "
                f"({r['correct'] / n:.1%}) from {r['oldest']} to {r['newest']}. "
                + changes
            )
        return lines + [
            "Up to 100 settled live forecasts per horizon. Replay is excluded."
        ]
    if horizon and horizon not in ("5", "15"):
        return ["Direction forecasts are available only at 5 and 15 minutes."]
    f = data["forecast"]
    if not f:
        return ["No current direction forecast is available for this close."]
    label = "Replay" if f.get("replay") else "Observed"
    lines = [f"{label} {f['current']} at {f['as_of']}."]
    for h in f["horizons"]:
        if horizon and str(h["minutes"]) != horizon:
            continue
        probs = h["probabilities"]
        points = {k: int(p * 10000) for k, p in probs.items()}
        order = sorted(probs, key=lambda k: points[k] - 10000 * probs[k])
        for k in order[: 10000 - sum(points.values())]:
            points[k] += 1
        values = ", ".join(f"{k.lower()} {v / 100:.2f}%" for k, v in points.items())
        lines.append(
            f"- In {h['minutes']} minutes · most probable {h['predicted']}. {values}."
        )
    if horizon:
        return lines
    return lines + [
        "These estimates describe the state at each future close. "
        "The current trend could end and restart before then."
    ]
