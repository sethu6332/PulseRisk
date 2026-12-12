"""Opt-in Groq evaluation against curated human-verified answer criteria.

This command is intentionally excluded from ordinary CI. It sends each case's
question and evidence package to Groq and records latency/token usage when the
provider returns it. Pricing is calculated only from an explicit versioned file.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from statistics import fmean

from pulserisk.evaluation.llm import evaluate_grounded_response
from pulserisk.evaluation.reporting import (
    build_report,
    describe_dataset,
    git_commit_sha,
    metric,
    write_report_atomic,
)
from pulserisk.investigation.llm import GroqChatClient, GroqProviderError

ROOT = Path(__file__).resolve().parents[1]


def load_curated_dataset(path: Path) -> dict:
    dataset = json.loads(path.read_text(encoding="utf-8"))
    if dataset.get("data_origin") != "curated_human_verified":
        raise ValueError(
            "Live evaluation requires data_origin='curated_human_verified'."
        )
    if not dataset.get("dataset_id") or not dataset.get("version"):
        raise ValueError("Live dataset requires dataset_id and version.")
    cases = dataset.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("Live evaluation dataset must contain at least one case.")
    for index, case in enumerate(cases):
        for field in ("case_id", "question", "evidence_package", "source_refs"):
            if field not in case:
                raise ValueError(f"Case {index} is missing {field}.")
    return dataset


def load_pricing(path: Path | None, model: str) -> dict | None:
    if path is None:
        return None
    pricing = json.loads(path.read_text(encoding="utf-8"))
    required = {
        "pricing_version",
        "model",
        "input_usd_per_million_tokens",
        "output_usd_per_million_tokens",
    }
    if not required.issubset(pricing):
        raise ValueError("Pricing file is missing required version/model/rate fields.")
    if not pricing["pricing_version"] or pricing["model"] != model:
        raise ValueError("Pricing version must be set and model must match GROQ_MODEL.")
    for name in (
        "input_usd_per_million_tokens",
        "output_usd_per_million_tokens",
    ):
        value = float(pricing[name])
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"{name} must be a finite non-negative number.")
        pricing[name] = value
    return pricing


def draft_text_and_citations(draft) -> tuple[str, list[str]]:
    statements = [
        draft.summary,
        *draft.historical_comparisons,
        *draft.hypotheses,
        *draft.limitations,
    ]
    sections = []
    refs = []
    for statement in statements:
        markers = " ".join(f"[[{ref}]]" for ref in statement.source_refs)
        sections.append(f"{statement.text} {markers}".strip())
        refs.extend(statement.source_refs)
    return " ".join(sections), refs


async def evaluate(
    *,
    dataset_path: Path,
    output_path: Path,
    pricing_path: Path | None = None,
) -> dict:
    if os.getenv("PULSERISK_LIVE_LLM_EVAL") != "1":
        raise RuntimeError(
            (
                "Set PULSERISK_LIVE_LLM_EVAL=1 to explicitly enable "
                "billable live evaluation."
            )
        )
    client = GroqChatClient()
    if not client.api_key:
        raise RuntimeError("GROQ_API_KEY is required for live evaluation.")

    dataset = load_curated_dataset(dataset_path)
    pricing = load_pricing(pricing_path, client.model)
    results = []
    errors = []
    latency_values = []
    prompt_tokens = []
    completion_tokens = []
    total_tokens = []

    for case in dataset["cases"]:
        started = time.perf_counter()
        client.last_usage = None
        try:
            draft = await client.generate_report(
                question=case["question"],
                evidence_package=case["evidence_package"],
            )
            latency_ms = (time.perf_counter() - started) * 1000
            latency_values.append(latency_ms)
            answer, cited_refs = draft_text_and_citations(draft)
            quality = evaluate_grounded_response(
                answer=answer,
                source_refs=case["source_refs"],
                required_claims=case.get("required_claims"),
                forbidden_claims=case.get("forbidden_claims"),
                require_abstention=bool(case.get("require_abstention")),
            )
            usage = client.last_usage or {}
            if "prompt_tokens" in usage:
                prompt_tokens.append(usage["prompt_tokens"])
            if "completion_tokens" in usage:
                completion_tokens.append(usage["completion_tokens"])
            if "total_tokens" in usage:
                total_tokens.append(usage["total_tokens"])
            results.append({
                "case_id": case["case_id"],
                "quality": quality,
                "latency_ms": round(latency_ms, 3),
                "token_usage": usage or None,
                "cited_source_refs": sorted(set(cited_refs)),
            })
        except Exception as exc:
            latency_ms = (time.perf_counter() - started) * 1000
            latency_values.append(latency_ms)
            category = (
                "provider_error"
                if isinstance(exc, GroqProviderError)
                else "evaluation_error"
            )
            errors.append({"case_id": case["case_id"], "category": category})
            results.append({
                "case_id": case["case_id"],
                "quality": None,
                "latency_ms": round(latency_ms, 3),
                "token_usage": None,
                "error_category": category,
            })

    quality_results = [
        item["quality"]
        for item in results
        if item["quality"] is not None
    ]
    pass_rate = (
        sum(bool(item["passed"]) for item in quality_results) / len(quality_results)
        if quality_results
        else None
    )
    if prompt_tokens and completion_tokens:
        token_value = {
            "prompt_tokens": sum(prompt_tokens),
            "completion_tokens": sum(completion_tokens),
            "total_tokens": sum(total_tokens) if total_tokens else None,
        }
        token_status = "passed"
        token_reason = None
    else:
        token_value = None
        token_status = "not_evaluable"
        token_reason = "The Groq response did not provide complete token usage fields."

    if pricing and prompt_tokens and completion_tokens:
        cost_value = (
            sum(prompt_tokens) * pricing["input_usd_per_million_tokens"]
            + sum(completion_tokens) * pricing["output_usd_per_million_tokens"]
        ) / 1_000_000
        cost_status = "passed"
        cost_reason = None
    else:
        cost_value = None
        cost_status = "not_evaluable"
        cost_reason = (
            "Provide a versioned pricing file and complete provider token usage."
            if pricing is None
            else "Provider token usage is unavailable."
        )

    dataset_descriptor = describe_dataset(
        dataset_id=dataset["dataset_id"],
        version=dataset["version"],
        path=dataset_path.resolve(),
        data_origin=dataset["data_origin"],
    )
    metrics = {
        "grounded_answer_pass_rate": metric(
            pass_rate,
            definition=(
                "Share of live structured answers passing deterministic citation, "
                "required-claim, forbidden-claim and abstention checks."
            ),
            sample_count=len(quality_results),
            status="passed" if pass_rate is not None else "not_evaluable",
            reason=None if pass_rate is not None else "No live answers were evaluated.",
        ),
        "mean_latency_ms": metric(
            fmean(latency_values) if latency_values else None,
            definition=(
                "Mean end-to-end Groq investigation generation latency "
                "in milliseconds."
            ),
            sample_count=len(latency_values),
            status="passed" if latency_values else "not_evaluable",
            reason=None if latency_values else "No live requests were attempted.",
        ),
        "token_usage": metric(
            token_value,
            definition="Provider-reported prompt, completion and total token counts.",
            sample_count=min(len(prompt_tokens), len(completion_tokens)),
            status=token_status,
            reason=token_reason,
        ),
        "estimated_cost_usd": metric(
            cost_value,
            definition=(
                "Estimated cost using the explicitly supplied versioned pricing "
                "configuration and provider-reported prompt/completion tokens."
            ),
            sample_count=min(len(prompt_tokens), len(completion_tokens)),
            status=cost_status,
            reason=cost_reason,
        ),
    }
    report = build_report(
        evaluation_name="groq-live-investigation-quality",
        datasets=[dataset_descriptor],
        configuration={
            "live_provider_calls": True,
            "model": client.model,
            "pricing_version": pricing["pricing_version"] if pricing else None,
            "pricing_model": pricing["model"] if pricing else None,
        },
        sample_counts={
            "cases": len(dataset["cases"]),
            "successful_quality_evaluations": len(quality_results),
            "provider_errors": len(errors),
        },
        metrics=metrics,
        model_metadata={"provider": "groq", "model": client.model},
        commit_sha=git_commit_sha(ROOT),
        errors=[
            f"{item['case_id']}: {item['category']}"
            for item in errors
        ],
        limitations=[
            (
                "Deterministic text and citation checks do not fully establish "
                "semantic factual correctness; human review remains required."
            ),
            "No LLM-as-judge is used as the sole quality authority.",
        ],
        warnings=[
            "API credentials and raw provider response bodies are not recorded."
        ],
    )
    report["results"] = results
    return write_report_atomic(report, output_path)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--pricing", type=Path)
    parser.add_argument("--confirm-live", action="store_true")
    args = parser.parse_args()
    if not args.confirm_live:
        raise SystemExit(
            "Add --confirm-live to confirm external, potentially billable calls."
        )
    output = args.output or (
        ROOT
        / "evals"
        / "reports"
        / f"groq-live-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    )
    if not output.is_absolute():
        output = ROOT / output
    destination = await evaluate(
        dataset_path=args.dataset,
        output_path=output,
        pricing_path=args.pricing,
    )
    print(destination.as_posix())


if __name__ == "__main__":
    asyncio.run(main())
