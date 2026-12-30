"""Application identity, read-only intent resolution and conversation references."""

import re
from datetime import UTC, datetime
from difflib import get_close_matches

from pulserisk.assistant.health import TOOLS
from pulserisk.assistant.planning import Clarify, window
from pulserisk.assistant.router import SYMBOL_RE
from pulserisk.assistant.schemas import AssistantIntent
from pulserisk.detection.online_iforest import FEATURE_NAMES

IDENTITY = (
    "You are PulseRisk, a cryptocurrency market surveillance and trend intelligence "
    "assistant. Binance Spot BTCUSDT closed 1m candles feed eight features: "
    + ", ".join(FEATURE_NAMES)
    + ". Online Isolation Forest scores anomalies. Logistic hazards estimate "
    "uninterrupted continuation and multinomial logistic regression predicts "
    "endpoint states at 5 and 15 minutes. FastAPI/LangGraph reads PostgreSQL, "
    "worker state and ticker cache for a React dashboard. Only approved read-only "
    "tools can establish live facts. Never invent platform entities, URLs, SQL, "
    "or diagnoses. Never recommend or place trades. No scripts unless requested. "
    "Answer briefly. Ask for clarification if evidence is insufficient. "
)
GUIDE = {
    "models": (
        "Online Isolation Forest detects unusual activity. A logistic hazard model "
        "estimates uninterrupted trend survival. Two calibrated multinomial logistic "
        "regressions predict the state at the 5- and 15-minute closes. These are "
        "state estimates, not guaranteed price moves."
    ),
    "product": (
        "PulseRisk monitors BTCUSDT on Binance Spot. Live Surveillance shows "
        "the four workers. Features displays eight measurements per closed minute. "
        "Anomaly Monitor shows unusual activity, Alert Center tracks alerts, and "
        "incidents group related alerts. Trend Intelligence estimates how long a "
        "trend may last and which state may be active in 5 or 15 minutes."
    ),
    "features": (
        "PulseRisk computes these eight features from 61 consecutive finalized "
        "one-minute candles.\n" + "\n".join(f"- {key}" for key in FEATURE_NAMES)
    ),
    "activity": (
        "Relative volume divides the current minute's volume by the mean over "
        "the prior 60 minutes. Trade-count ratio uses the same comparison for "
        "trade counts. A ratio of 2 means twice the recent average. Volume "
        "imbalance is buy volume minus sell volume divided by their sum. "
        "Positive values indicate more buy volume."
    ),
    "returns": (
        "The 1-minute log return is the natural log of the latest close divided "
        "by the previous close. The 1-hour return is the fractional price change "
        "over 60 minutes. Volatility is the population standard deviation of "
        "1-minute log returns over the selected 5, 15 or 60 minutes."
    ),
    "assistant": (
        "I can check worker status, compare the last two feature updates, look "
        "up alerts and incidents, and report BTCUSDT trends and forecasts. "
        "Try asking 'Is kline ingestion working?' or 'Show the last 3 alerts'. "
        "I cannot operate workers or place trades."
    ),
    "candles": (
        "Kline ingestion saves Binance candles with open, high, low, close, volume "
        "and trade activity. The live ticker can change every second. Features "
        "and trends wait for finalized one-minute candles."
    ),
    "alerts": (
        "Online Isolation Forest scores unusual combinations of the eight features. "
        "The detector needs 60 warm-up observations. Calibration needs 200 prior "
        "scores and ranks each score against up to 1,000 prior scores. Stored "
        "history can seed both. Alert ranks start at 0.990 for medium, 0.995 for "
        "high and 0.999 for critical. Rank measures rarity, not direction. "
        "Related alerts are grouped into incidents for investigation."
    ),
    "trend": (
        "Trend Intelligence classifies uptrend, downtrend or sideways using "
        "normalized 30-minute momentum and three consecutive confirmations. "
        "Continuation estimates whether the same directional episode lasts "
        "uninterrupted. Direction estimates the state at the exact future close, "
        "even if the trend ends and restarts. Both use 5 and 15 minutes. "
        "A trend can end by going sideways."
    ),
    "controls": (
        "I can check status but cannot start or stop workers. In Live Surveillance, "
        "use Start all or Start remaining, or use an individual worker control. "
        "For fresh scores, run Kline ingestion, Feature processing and Anomaly "
        "detection together. The price ticker runs independently."
    ),
}


def latest_records(q):
    """Handle simple record lookups locally. Leave filters and IDs to the planner."""
    match = re.fullmatch(
        r"(?:(?:show|give|tell|list|fetch)(?: me)? |what(?: is| are|'s) )?"
        r"(?:(?:my|our|the) )?(?:current|last|latest|recent|newest) "
        r"(?:(\d{1,3}) )?(?:(?:closed|finalized|stored) )?"
        r"(candles?|kline|(?:anomaly )?scores?|features?(?: values?)?|"
        r"alerts?|incidents?)[ ?!.]*",
        q,
    )
    if not match:
        return None
    count, kind = match.groups()
    limit = int(count) if count else (5 if kind.endswith("s") else 1)
    if not 1 <= limit <= 100:
        return None
    if "feature" in kind and not count:
        limit = 1
    tool = next(
        tool
        for word, tool in (
            ("alert", "get_alerts"),
            ("incident", "get_incidents"),
            ("score", "get_scores"),
            ("feature", "get_features"),
            ("candle", "get_candles"),
            ("kline", "get_candles"),
        )
        if word in kind
    )
    return AssistantIntent(route="market", market_tool=tool, limit=limit)


def basic_intent(question):
    q = re.sub(r"\bk[\s‐‑–—-]*lines?\b", "kline", question.casefold().replace("_", " "))
    q = " ".join(q.split())
    q = re.sub(
        r"\b(8|eight)[- ]*(?:market )?feat(?:ure|uer|ur|re)s?\b", "eight features", q
    )
    if re.fullmatch(
        r"(?:(?:are|is|what about|how about|and|check) )?(?:the )?all (?:8|eight)"
        r"(?: (?:ok|okay|working|running|updating))?[?!. ]*",
        q,
    ):
        q = "are all eight features working"
    if re.search(
        r"\b(code|repository|implementation|architecture|research|files?)\b", q
    ):
        return None
    if record := latest_records(q):
        return record
    symbol = SYMBOL_RE.search(q)
    system = re.search(
        r"\b(kline|ingest\w*|workers?|monitoring|pipeline|surveillance|"
        r"feeds?|ticker|system|services?|pulse ?risk|database|backend)\b",
        q,
    )
    stage = re.search(
        r"\b(features?|candles?|scores?|anomaly detect\w*|detector|"
        r"anomalies|data|price|chart|dashboard|isolation forest)\b",
        q,
    )
    health = re.search(
        r"\b(working|running|active|alive|online(?! isolation forest)|offline|"
        r"stopped|status|health\w*|"
        r"stale|stuck|frozen|freeze|moving|updat\w*|delayed|lag\w*|behind|missing|"
        r"broken|fresh|receiving|coming|connected|failing|failed|heartbeat|"
        r"flowing|changing|operational|paused|warm.?up|processing|not live|stalled)\b",
        q,
    )
    topic = None
    if re.fullmatch(
        r"(?:is |are )?(?:all|everything|all systems|all four|all 4) "
        r"(?:working|running|ok|okay|healthy)[ ?!.]*",
        q,
    ):
        topic = "status"
    if re.search(
        r"\b(no alerts|not getting (?:any )?alerts|no scores|"
        r"aren.t (?:there |i getting )?(?:any )?alerts)\b",
        q,
    ):
        topic = "no_alerts"
    if (
        re.search(r"\b(price|trading at|worth)\b", q)
        and not (
            health
            or re.search(
                r"history|change|yesterday|last|ago|forecast|predict|alert|incident|"
                r"trend|direction|ticker|\d+ ?[mhd]",
                q,
            )
        )
        and re.search(r"\b(btc|bitcoin|current|live|latest|now)\b|usdt\b", q)
        and not re.search(r"\b(eth|ethereum|sol|doge|xrp)\b", q)
    ):
        return AssistantIntent(
            route="market",
            market_tool="get_overview",
            symbol=symbol[1] if symbol else "BTCUSDT",
            query="price",
        )

    if re.fullmatch(
        r"(?:what about |how about |and )(?:the )?(?:8 |eight )?"
        r"(features?|ticker|kline|anomaly detection|detector)[ ?!.]*",
        q,
    ):
        health = True
    if (
        "feature" in q
        and re.search(
            r"\b(ok|okay|fine|functioning|operating|workin|work|live|check|"
            r"calculating|computed|being calculated|available|refreshing|moving)\b",
            q,
        )
        and not q.startswith(("how do", "how are", "how is"))
    ):
        health = True
    if re.fullmatch(
        r"(?:(?:what about|how about|and|are|is) )?(?:the )?(?:all )?"
        r"(?:eight )?features[ ?!.]*",
        q,
    ):
        health = True
    if (system or stage) and re.search(r"\b(start|restart|stop|enable|disable)\b", q):
        topic = "controls"
    elif (
        not topic
        and (system or stage)
        and (
            health
            or re.search(
                r"\b(is it live|live feed|ticker live|what.s wrong|workers|not work)\b",
                q,
            )
        )
    ):
        if "feature" in q:
            topic = "feature_processing"
        elif re.search(r"anomaly|detector|isolation forest|score", q):
            topic = "anomaly_detection"
        elif "kline" in q or "ingest" in q or "candle" in q:
            topic = "kline_ingestion"
        elif "ticker" in q:
            topic = "live_price_ticker"
        else:
            topic = "status"
    elif (
        not topic
        and re.search(
            r"\b(what (?:is|are|does|can)|explain|how (?:do|does|is|are)|"
            r"difference|define|meaning|list the (?:8|eight))\b",
            q,
        )
        and not re.search(
            r"\b(latest|current|recent|now|today|last|my|accuracy|accurate|probability)\b"
            r"|#\d|(?:alert|incident) \d|\d+[- ]?(?:m|min|minutes?)\b",
            q,
        )
    ):
        if re.search(r"what can you do|what can i ask", q):
            topic = "assistant"
        elif "feature" in q:
            topic = "features"
        elif re.search(r"relative volume|volume imbalance|trade.count ratio", q):
            topic = "activity"
        elif re.search(r"volatility|log return|hourly return", q):
            topic = "returns"
        elif re.search(r"alert|incident|anomal|isolation forest|calibrat|severity", q):
            topic = "alerts"
        elif "kline" in q or "ingestion" in q or "candle" in q:
            topic = "candles"
        elif re.search(
            r"continuation|trend intelligence|direction forecast|trend ending", q
        ):
            topic = "trend"
        elif re.search(r"pulse ?risk|live surveillance|what can you do", q):
            topic = "product"
    if not topic and re.fullmatch(
        r"(?:check |show )?(?:kline(?: ingestion)?|monitoring|workers|system status|"
        r"feature processing|anomaly detection|live price ticker|system health)[ ?!.]*",
        q,
    ):
        topic = "status"
    if not topic and re.fullmatch(
        r"(?:is )?(?:kline ingestion|kline|monitoring|ticker|feature processing) "
        r"(?:on|off|live|ok|okay|down)[ ?!.]*",
        q,
    ):
        topic = "status"
    if not topic and re.fullmatch(
        r"(?:why is it stuck|is it working now|check again|how about now|"
        r"is it still running|is it running|what about now)[ ?!.]*",
        q,
    ):
        topic = "recheck"
    if not topic:
        return None
    return AssistantIntent(
        route="market",
        market_tool=TOOLS.get(topic, "get_product_guide"),
        symbol=symbol[1] if symbol else "BTCUSDT",
        query=topic,
    )


VOCABULARY = (
    "features",
    "feature",
    "ingestion",
    "anomaly",
    "detector",
    "working",
    "forecasting",
    "prediction",
    "running",
    "candles",
    "pipeline",
    "updating",
    "alerts",
    "incidents",
    "pulserisk",
    "processing",
    "receiving",
    "delayed",
    "system",
    "ticker",
)


def normalize(question):
    q = question.casefold().replace("’", "'").replace("_", " ")

    def repair(match):
        word = match[0]
        if word in VOCABULARY or word in ("trending", "trading", "return", "worked"):
            return word
        candidates = get_close_matches(word, VOCABULARY, n=1, cutoff=0.84)
        return candidates[0] if candidates else word

    return re.sub(r"\b[a-z]{5,18}\b", repair, " ".join(q.split()))


def operator_intent(question, memory=None):
    memory = memory or {}
    q = normalize(question)
    symbol = SYMBOL_RE.search(q)

    def use(tool, topic=None, follow=False):
        return AssistantIntent(
            route="market",
            market_tool=tool,
            query=topic,
            symbol=symbol[1]
            if symbol
            else memory.get("symbol", "BTCUSDT")
            if follow
            else "BTCUSDT",
        )

    if re.search(
        r"\b(architecture|implementation|repository|source code|research|files?)\b", q
    ):
        return None
    if re.search(
        r"\b(buy|sell|short|long) (?:btc|bitcoin|now)|place (?:an? )?order|"
        r"should i trade",
        q,
    ):
        raise Clarify(
            "I can explain market observations, but cannot recommend or execute trades."
        )
    if re.search(r"\bhow many|count|total", q) and re.search(
        r"candles?|k[ -]?lines?", q
    ):
        step = use("get_candle_count")
        step.start_time, step.end_time = window(q, datetime.now(UTC))
        return step
    conceptual = re.search(
        r"^(?:explain|describe|what (?:are|is|models?)|how (?:do|does|are))", q
    )
    live = re.search(
        r"\b(now|today|last|latest|running|live|working|current|delayed|stuck|"
        r"health|status|active|updating|recent|prediction for)\b",
        q,
    )
    named = next((k for k in FEATURE_NAMES if k.replace("_", " ") in q), None)
    if re.search(r"\b(relative volume|volume imbalance|trade count ratio)\b", q):
        named = named or (
            "relative_volume_1m"
            if "relative volume" in q
            else "volume_imbalance_1m"
            if "imbalance" in q
            else "trade_count_ratio"
        )
    if (
        named
        and (live or "value" in q or not conceptual)
        and not re.search(r"yesterday|past|last \d|historical|ago|history", q)
    ):
        return use("get_feature_health", named)
    if (
        re.search(r"next|forecast|predict", q)
        and re.search(r"trend|direction", q)
        and re.search(r"(?:5|15|five|fifteen)[ -]?m", q)
    ):
        return None
    if re.search(r"\b(how|explain|describe)\b", q) and re.search(
        r"architecture|system design|data flow", q
    ):
        return None
    if conceptual and not live and not re.search(r"#|(?:alert|incident) \d", q):
        if re.search(r"anomaly detect|isolation forest|anomaly model|calibrat", q):
            return use("get_product_guide", "alerts")
        if re.search(r"models?|predict|machine learning|\bml\b", q) and not re.search(
            r"next|future|minutes?", q
        ):
            return use("get_product_guide", "models")
        if "feature" in q and not re.search(r"wrong|problem|delay|calculat.*when", q):
            return use("get_product_guide", "features")
        if re.search(r"who are you|what are you|what is pulse ?risk", q):
            return use("get_product_guide", "product")
    if re.fullmatch(r"(who are you|what do you do|what is your purpose)[?.! ]*", q):
        return use("get_product_guide", "product")
    if re.search(
        r"no alerts|(?:haven't|have not|not|never|aren't|didn't|don't|zero|"
        r"without).*alerts?",
        q,
    ) and not re.search("incident|#|compare", q):
        return use("get_detector_health", "no_alerts")
    if "worker" in q and re.search(r"stopped|inactive|not running", q):
        return use("get_system_health", "stopped_workers")
    if re.search(r"\b(pipeline|end.to.end|processing chain)\b", q) and not conceptual:
        return use("get_pipeline_health", "pipeline")
    if re.search(
        r"everything|all systems|system|pulse ?risk|anything|something|all workers", q
    ) and re.search(
        r"wrong|issues?|problem|okay|fine|working|healthy|broken|down|"
        r"up and running|good|trouble|offline",
        q,
    ):
        return use("get_system_health", "status")
    if re.search(r"predict|forecast|model|\bml\b|machine learning", q) and re.search(
        r"running|working|healthy|online|active|broken|down|status|stuck|"
        r"operational|functioning",
        q,
    ):
        if re.search("predict|forecast|trend|direction", q):
            return use("get_forecasting_health", "forecasting")
        if re.search("anomaly|isolation|detector", q):
            return use("get_detector_health", "anomaly_detection")
        return use("get_pipeline_health", "models")
    if "feature" in q and not re.search(r"start|stop|enable|disable", q):
        if re.search(r"last.*(calculat|process|updat|time)|when|timestamp", q):
            return use("get_feature_health", "time")
        if re.search(r"other|remaining|values|readings", q) and not re.search(
            "yesterday|past|hours ago", q
        ):
            return use("get_feature_health", "values", True)
        if re.search(
            r"(are|is|check|about|status|working|ok|stuck|delay|live|updating|"
            r"running|moving|fine|healthy|fresh)",
            q,
        ) and not re.search(
            r"last \d|yesterday|history|historical|past|explain|how do", q
        ):
            return use("get_feature_health", "feature_processing")
    if re.search(r"ingest|k[ -]?line|candles?", q) and re.search(
        r"arriv|receiv|streaming|coming|flowing|still getting|are we getting|"
        r"up to date|alive|last.*(close|receive).*when|when.*last",
        q,
    ):
        return use("get_ingestion_health", "kline_ingestion")
    last = memory.get("health_tool")
    if last and re.fullmatch(
        r"(?:why(?: is (?:it|that)(?: delayed| stuck)?)?|which (?:one|ones|"
        r"feature).*|(?:show|give|tell).*latest value[s]?|what about (?:it|now)|"
        r"check again|how about now|is it (?:still )?(?:running|"
        r"working)(?: now)?)[?!. ]*",
        q,
    ):
        topic = memory.get("topic")
        if last == "get_feature_health":
            if "value" in q:
                topic = (
                    "values" if "values" in q else memory.get("feature") or "resolve"
                )
            elif "which" in q:
                topic = "delay"
            elif "why" in q:
                topic = "why"
        return use(last, topic, True)
    if (
        re.search(r"\b(why|which one|what about it)\b", q)
        and not last
        and len(q.split()) <= 2
    ):
        raise Clarify("Which worker, feature or record do you mean?")
    local = basic_intent(q)
    if local and local.query == "recheck":
        raise Clarify("Which worker or model should I check?")
    return local


def application_question(question):
    return bool(
        SYMBOL_RE.search(question)
        or re.search(
            r"pulse ?risk|our |my |we |system|worker|pipeline|ingest|k[ -]?line|"
            r"candles?|feature|ticker|dashboard|backend|model|alert|incident|"
            r"database|forecast|predict|detector|market|btc|bitcoin|trend|anomal|"
            r"monitor|data feed|live|service|endpoint|api|health|delayed|stuck|"
            r"latest|current",
            normalize(question),
        )
    )
