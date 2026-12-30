"""Render record values directly, keeping generated interpretation separate."""

import re

from pulserisk.assistant.health import HEALTH_TOOLS
from pulserisk.assistant.knowledge import UNSAFE
from pulserisk.detection.online_iforest import FEATURE_NAMES


def fields(values):
    def display(v):
        if isinstance(v, dict):
            return "(" + fields(v) + ")"
        return "unavailable" if v is None else str(v)

    return " · ".join(
        f"{k.replace('_', ' ')} {display(v)}" for k, v in values.items() if v != {}
    )


def market_report(step, output):
    data = output["result"]
    tool = output["tool"]
    ref = f"[[market:query:{tool}]]"
    memory = {"symbol": step.symbol}
    if data is None:
        return f"No {step.symbol} incident found for ID {step.incident_id}.", memory
    lines = [
        f"## {step.symbol} · {tool.removeprefix('get_').replace('_', ' ')} · UTC {ref}"
    ]
    if tool in HEALTH_TOOLS or tool == "get_product_guide":
        if tool in HEALTH_TOOLS:
            memory.update(health_tool=tool, topic=step.query)
            if tool == "get_feature_health" and len(data.get("issues", {})) == 1:
                memory["feature"] = next(iter(data["issues"]))
            if step.query in FEATURE_NAMES:
                memory["feature"] = step.query
        return "\n".join(data["lines"]) + " " + ref, memory
    if tool in ("get_direction", "get_direction_accuracy"):
        from pulserisk.assistant.trends import direction_report

        horizon = step.query if step.query and step.query.isdigit() else None
        return "\n".join(direction_report(data, tool, horizon)) + " " + ref, memory
    if tool in ("get_trend", "get_trend_history"):
        from pulserisk.assistant.trends import trend_report

        return "\n".join(lines + trend_report(data)), memory
    if (
        step.start_time
        and tool != "get_market_analytics"
        and not (step.incident_id or step.incident_ids or step.alert_ids)
    ):
        lines.append(
            f"From {step.start_time.isoformat()} until "
            f"{step.end_time or 'now'} (exclusive)."
        )
    if tool == "get_market_analytics":
        summary = data["summary"]
        stats = data["statistics"]
        lines.extend(
            [
                "## Calculated results",
                "Binance spot · finalized 1m candles · prices in quote "
                "currency · base and quote volumes in their respective "
                "assets.",
                fields(summary) + " [[market:analytics:summary]]",
                fields(stats) + " [[market:analytics:statistics]]",
                "Return uses first open to last close. Drawdown uses running "
                "high to close. Volatility is the square root of summed "
                "squared log returns without annualization. Imbalance is net "
                "buy volume divided by total directional volume.",
                "Missing minutes can limit coverage. Alert rates use the "
                "entire requested period.",
            ]
        )
        if not summary["sample_counts"]["candles"]:
            lines.append("No finalized candles in this window.")
        for peak in data["peaks"].get("feature_peaks", []):
            if peak["value"] is not None:
                lines.append(fields(peak) + " [[market:analytics:peaks]]")
    elif tool == "get_overview":
        if step.query == "price":
            price = data.get("latest_trade_price")
            if price is None:
                return f"No price is available for {step.symbol}. {ref}", memory
            source = data["latest_price_source"]
            label = (
                "Live Binance ticker"
                if source == "binance_ticker"
                else f"Live quote unavailable. Last stored {source}"
            )
            return (
                f"{label} · {step.symbol} {price} at {data['latest_trade_time']} {ref}",
                memory,
            )
        lines.append(fields(data))
        if data.get("latest_price_source") != "binance_ticker":
            lines.append(
                "Live ticker unavailable. Check the persisted observation time."
            )
    else:
        lines.append("## Observed facts")
        if "incident" in data:
            rows = [data["incident"]]
        else:
            rows = data.get("incidents", data.get("alerts", data.get("rows", [])))
        kind = (
            "incident"
            if "incident" in data or "incidents" in data
            else "alert"
            if "alerts" in data
            else tool
        )
        if kind in ("incident", "alert"):
            memory.update(
                kind=kind,
                ids=[r["id"] for r in rows],
                linked={str(r["id"]): r.get("incident_id") for r in rows},
            )
        if not rows:
            lines.append("No matching persisted records.")
        else:
            lines.append(f"Showing {len(rows)} records. List limit {step.limit}.")
            if kind == "alert" and not step.alert_ids:
                lines.append(
                    "Newest first by feature time. Select an ID for candle context."
                )
        for row in rows:
            display = row
            if kind == "alert" and not step.alert_ids:
                display = {
                    k: v
                    for k, v in row.items()
                    if k
                    not in {
                        "model_score_id",
                        "created_at",
                        "alert_threshold",
                        "features",
                    }
                }
                if step.severities:
                    display["features"] = row.get("features", {})
            lines.append(f"- {fields(display)} [[market:{kind}:{row['id']}]]")
        if "incident" in data:
            lines.append("Linked alert timeline (earliest 100)")
            for row in data["alerts"]:
                lines.append(
                    f"- {row['feature_time']} · {row['severity']} · "
                    f"calibrated score {row['calibrated_score']} "
                    f"[[market:alert:{row['id']}]]"
                )
        missing = data.get("missing_ids") or data.get("not_found_or_wrong_symbol")
        if missing:
            lines.append(f"IDs unavailable for this symbol: {missing}.")
        if data.get("previous_found") is False:
            lines.append("No earlier matching record found.")
        if data.get("comparison"):
            lines.extend(["## Calculated results", fields(data["comparison"])])
        if kind == "incident":
            lines.append(
                "Incident span measures first to last linked alert. It does "
                "not establish the duration of a cause."
            )
        if kind in ("incident", "alert") and rows:
            lines.append(
                "Snapshots describe conditions, not causal feature "
                "attribution. Anomalies do not prove manipulation or predict "
                "price direction."
            )
            if any(
                not (r.get("features") or r.get("peak_feature_snapshot")) for r in rows
            ):
                lines.append("Some feature snapshots are unavailable.")
    return "\n".join(lines), memory


def check_narrative(text, sources):
    """Keep numerical market statements in deterministic output only."""
    plain = re.sub(r"\[\[[^\]]+\]\]", "", text)
    if UNSAFE.search(plain) or re.search(r"https?://|\[\d+\]|\]\(", plain):
        raise ValueError("Unverified material")
    if sources:
        for line in text.splitlines():
            if not line.strip() or re.fullmatch(
                r"## (?:Answer|Hypotheses|Observed facts|Limitations|Research|Project)",
                line.strip(),
            ):
                continue
            cited = re.findall(r"\[\[([^\]]+)\]\]", line)
            if not cited:
                raise ValueError("Uncited statement")
            evidence = " ".join(
                str(s.get("label", "")) + " " + s["excerpt"]
                for s in sources
                if s["source_ref"] in cited and s["source_type"] == "project_code"
            )
            clean = re.sub(r"\[\[[^\]]+\]\]", "", line)
            for token in re.findall(r"[\w./-]+", clean):
                if (
                    any(c.isdigit() for c in token)
                    or re.search(r"\.(?:py|jsx?|md|toml)\b", token)
                ) and (
                    not re.search(r"[A-Za-z_]", token)
                    or token.rstrip(".") not in evidence
                ):
                    raise ValueError("Unsupported number or path")
