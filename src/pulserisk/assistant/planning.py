"""Turn a proposed intent into bounded, independently validated reads."""

import re
from datetime import UTC, datetime, timedelta

from pulserisk.assistant.router import SYMBOL_RE
from pulserisk.assistant.schemas import AssistantIntent

ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
REFERENCE = re.compile(
    r"\b(it|that one|this one|those|them|that alert|that incident|"
    r"the former|the latter)\b"
)
PROJECT = re.compile(
    r"\b(code|architecture|implementation|repository|class|"
    r"function|pipeline|source files?|detection model|"
    r"feature attribution)\b"
)
RESEARCH = re.compile(r"\b(literature|research|papers?|studies|publications?|rag)\b")
TIME = re.compile(
    r"\b(\d+|one|seven|twenty.four)[ -]*(minutes?|mins?|m|hours?|"
    r"hrs?|h|days?|d|weeks?|w)\b"
)
IDS = re.compile(
    r"(?:\b(?:alerts?|incidents?|ids?)\s*(?:ids?)?\s*[:#]?\s*|"
    r"#)(\d+)(?![\w-]|\s*(?:hours?|days?|minutes?))"
)


class Clarify(ValueError):
    """Ask for missing user input before any data access."""


def window(q, now):
    if "yesterday" in q:
        end = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return end - timedelta(days=1), end
    if "today" in q:
        return now.replace(hour=0, minute=0, second=0, microsecond=0), now
    period = re.sub(r"\b\d+[mhdw]\s+(?:interval|candles?|klines?)\b", "", q)
    match = TIME.search(period)
    if match:
        n, unit = match.groups()
        count = int(n) if n.isdigit() else {"one": 1, "seven": 7}.get(n, 24)
        minutes = count * {"m": 1, "h": 60, "d": 1440, "w": 10080}[unit[0]]
        if not 0 < minutes <= 60 * 24 * 90:
            raise Clarify("Choose a period between one minute and 90 days.")
        return now - timedelta(minutes=minutes), now
    if "past month" in q or "last month" in q:
        return now - timedelta(days=30), now
    if "past week" in q or "last week" in q:
        return now - timedelta(days=7), now
    return None, None


def plan(question, proposal, memory, now=None):
    q = question.casefold()
    now = now or datetime.now(UTC)
    sym = SYMBOL_RE.search(q)
    symbol = sym[1].upper() if sym else memory.get("symbol", proposal.symbol)
    if symbol != memory.get("symbol"):
        memory = {}
    project = bool(
        PROJECT.search(q) or proposal.include_project or proposal.route == "project"
    )
    research = bool(
        RESEARCH.search(q) or proposal.include_research or proposal.route == "research"
    )
    match = re.search(r"\b(alerts?|incidents?)\b", q)
    if re.search(r"\balerts?\b", q) and re.search(r"\bincidents?\b", q) and "#" in q:
        raise Clarify("Specify one record type per ID lookup.")
    kind = match[1].rstrip("s") if match else memory.get("kind")
    ordinal = re.search(r"\b(" + "|".join(ORDINALS) + r"|\d+(?:st|nd|rd|th))\b", q)
    if ordinal and ordinal[1] == "first" and re.search(r"first \d+", q):
        ordinal = None
    previous = bool(
        re.search(r"\b(previous|prior|preceding)\b", q)
        and re.search(r"compare|versus|\bvs\b|against|with", q)
    )
    ids = [int(x) for x in IDS.findall(q)]
    if not ids and kind:
        proposed = (
            proposal.alert_ids
            if kind == "alert"
            else proposal.incident_ids or [proposal.incident_id]
        )
        ids = [
            i
            for i in proposed
            if i
            and re.search(rf"(?<![\w.-]){i}(?![\w.-])", q)
            and re.search(rf"\b{i}\s+(?:and|versus|vs)|(?:versus|vs|and)\s+{i}\b", q)
        ]
    if ids:
        extra = re.search(
            r"(?:#?"
            + str(ids[0])
            + r")\s*(?:and|,|vs\.?|versus|with|to|&)\s*#?(\d+)\b",
            q,
        )
        while extra:
            ids.append(int(extra[1]))
            extra = re.match(
                r"\s*(?:,|and|vs|&)\s*#?(\d+)\b", extra.string[extra.end() :]
            )
    ids = list(dict.fromkeys(ids))
    if (
        re.search(r"\b(?:alert|incident)\s+(?:id\s*[:#]?\s*(?!\d)\w+|#?-\d+)", q)
        and not ids
    ):
        raise Clarify("Please provide a positive numeric alert or incident ID.")
    if ids and (min(ids) < 1 or max(ids) >= 2**63 or len(ids) > 10):
        raise Clarify("Provide one to ten positive record IDs.")
    follow = ordinal or REFERENCE.search(q) or previous
    if follow and (
        memory.get("ids") or match or ordinal or re.search("investigate|compare", q)
    ):
        existing = memory.get("ids", [])
        if ordinal:
            word = ordinal[1]
            index = ORDINALS.index(word) if word in ORDINALS else int(word[:-2]) - 1
            existing = existing[index : index + 1] if index >= 0 else []
        if "the former" in q or "the latter" in q:
            if len(existing) != 2:
                raise Clarify("Please specify which two records you mean.")
            existing = [existing[0 if "the former" in q else 1]]
        if previous and kind == "incident" and memory.get("kind") == "alert":
            existing = [memory.get("linked", {}).get(str(i)) for i in existing]
        elif kind != memory.get("kind") and existing:
            existing = []
        if not ids:
            if (
                not existing
                or None in existing
                or (len(existing) != 1 and not re.search(r"\b(them|those)\b", q))
            ):
                raise Clarify("Which record do you mean? Please give its type and ID.")
            if len(existing) > 10:
                raise Clarify("Select at most ten record IDs for comparison.")
            ids = existing
    if ids and not kind:
        raise Clarify("Is this an alert ID or a grouped incident ID?")
    start, end = window(q, now)
    market_signal = bool(
        sym
        or ids
        or start
        or re.search(
            r"\b(live|latest|recent|current|show|list|fetch|retrieve|"
            r"persisted|stored)\b",
            q,
        )
    )
    conceptual = re.match(
        r"(explain|define|what (?:is|are)|teach|describe|how (?:is|does|do))\b", q
    )
    if conceptual and not (
        market_signal
        or project
        or research
        or "pulserisk" in q
        or proposal.route == "incident"
    ):
        return [AssistantIntent(route="general")]
    tool = proposal.market_tool
    if re.search(r"analytics|market report|drawdown", q) and not ids and not match:
        tool = "get_market_analytics"
    elif match or ids or proposal.route == "incident":
        if kind == "alert":
            tool = "get_alerts"
        elif len(ids) > 1:
            tool = "compare_incidents"
        elif ids:
            tool = "get_incident_detail"
        else:
            tool = "get_incidents"
    elif re.search(r"\b(candles?|klines?)\b", q):
        tool = "get_candles"
    elif "score" in q and "report" not in q:
        tool = "get_scores"
    elif "feature" in q and market_signal:
        tool = "get_features"
    elif (
        re.search(
            r"analytics|report|drawdown|returns?|volatility|imbalance|"
            r"volume|statistics",
            q,
        )
        and market_signal
    ):
        tool = "get_market_analytics"
    elif re.search(r"price|overview|ticker|trading at", q):
        tool = "get_overview"
    if tool is None and sym and not (research or project):
        tool = "get_market_analytics" if start else "get_overview"
    if research and not (sym or ids or start or match or proposal.include_research):
        tool = None
    if project and not (
        sym
        or ids
        or start
        or proposal.include_project
        or re.search("latest|recent|current", q)
    ):
        tool = None
    if (research or project) and not (
        market_signal or ids or proposal.include_project or proposal.include_research
    ):
        tool = None
    if tool in ("compare_incidents", "get_incident_detail") and not ids:
        raise Clarify("Please specify the incident IDs to look up.")
    if previous and len(ids) != 1:
        raise Clarify("Select a single record for comparison with its predecessor.")
    if (
        proposal.route == "incident"
        and not ids
        and not market_signal
        and not (project or research)
    ):
        raise Clarify(
            "Which incident should I investigate? Provide its ID or request the latest."
        )
    if "compare" in q and len(ids) == 1 and not previous and not (project or research):
        raise Clarify("Please give a second ID or specify the previous record.")
    limits = re.search(
        r"\b(?:latest|last|top|recent|first|show|list|"
        r"limit)\s+(\d+)\b(?![ -]*(?:hours?|days?|minutes?|weeks?))",
        q,
    )
    limit = int(limits[1]) if limits else proposal.limit
    if not 1 <= limit <= 100:
        raise Clarify("Choose a limit from 1 to 100.")
    severities = re.findall(r"\b(critical|high|medium)\b", q)
    if not severities and "serious" in q:
        severities = ["critical", "high"]
    if not severities and proposal.severity:
        severities = [proposal.severity]
    if not start and (
        re.search(r"\d{4}-\d\d-\d\d", q)
        or re.search(r"\b(during|since|between|from|before|after)\b", q)
        and (proposal.start_time or proposal.since)
    ):
        start, end = proposal.start_time or proposal.since, proposal.end_time
        if not start:
            raise Clarify("Specify an unambiguous UTC start and end time.")
    if start and not start < (end or now) <= start + timedelta(days=90):
        raise Clarify("Use an increasing window of at most 90 days.")
    interval = re.search(r"\b(\d+[mhdw])\s+(?:interval|candles?|klines?)\b", q)
    if start and not end:
        end = now
    if tool == "get_overview" and start:
        tool = "get_candles"
    if tool == "get_incidents" and re.search(
        r"\b(latest|last|newest) (?:critical |high )?incident\b", q
    ):
        limit = 1
    steps = []
    extras = list(proposal.additional_tools)
    if tool and not ids and "alerts" in q and "incidents" in q:
        extras.extend(["get_alerts", "get_incidents"])
    if tool and re.search(r"\b(?:live|current|latest) price\b", q) and not start:
        extras.append("get_overview")
    if (
        tool
        and tool != "get_market_analytics"
        and re.search("analytics|drawdown|market report", q)
    ):
        extras.append("get_market_analytics")
    names = list(dict.fromkeys(([tool] if tool else []) + extras))
    if len(names) > 4:
        raise Clarify("Please narrow the request to four market tools at a time.")
    for name in names:
        primary = name == tool
        steps.append(
            AssistantIntent(
                route="market",
                market_tool=name,
                symbol=symbol,
                limit=limit,
                start_time=start,
                end_time=end,
                since=start,
                interval=interval[1] if interval else proposal.interval,
                status=proposal.status if name == "get_alerts" else None,
                severities=list(dict.fromkeys(severities)),
                previous=previous and primary,
                alert_ids=ids if primary and name == "get_alerts" else [],
                incident_ids=ids if primary and name == "compare_incidents" else [],
                incident_id=ids[0]
                if primary and name == "get_incident_detail"
                else None,
            )
        )
    if project:
        steps.append(AssistantIntent(route="project", symbol=symbol))
    if research:
        steps.append(AssistantIntent(route="research", symbol=symbol))
    return steps or [AssistantIntent(route="general")]
