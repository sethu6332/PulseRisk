"""Evaluate the live project-code index against the golden retrieval corpus."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from statistics import fmean
from typing import Any

from pulserisk.config import PROJECT_ROOT
from pulserisk.evaluation.reporting import (
    build_report,
    describe_dataset,
    git_commit_sha,
    metric,
    write_report_atomic,
)
from pulserisk.evaluation.retrieval import evaluate_project_case
from pulserisk.retrieval.embeddings import OllamaEmbeddingProvider
from pulserisk.retrieval.project_code import search_project_code
from pulserisk.storage.database import SessionFactory


async def run(output: Path | None = None) -> dict[str, Any]:
    cases_path = PROJECT_ROOT / "evals" / "project_rag_golden.json"
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    embedder = OllamaEmbeddingProvider()
    outcomes = []

    async with SessionFactory() as session:
        for case in cases:
            results = await search_project_code(
                session, embedder, query=case["question"], limit=10
            )
            outcomes.append(evaluate_project_case(case, results, k=5))

    file_recalls = [
        item["file_recall_at_k"]
        for item in outcomes
        if item["file_recall_at_k"] is not None
    ]
    symbol_recalls = [
        item["symbol_recall_at_k"]
        for item in outcomes
        if item["symbol_recall_at_k"] is not None
    ]
    file_mrr = [
        item["file_mrr"]
        for item in outcomes
        if item["file_mrr"] is not None
    ]
    symbol_mrr = [
        item["symbol_mrr"]
        for item in outcomes
        if item["symbol_mrr"] is not None
    ]
    file_case_hits = sum(
        bool(set(item["expected_files"]) & set(item["retrieved_files"]))
        for item in outcomes
    )
    symbol_case_hits = sum(
        bool(set(item["expected_symbols"]) & set(item["retrieved_symbols"]))
        for item in outcomes
    )

    dataset = describe_dataset(
        dataset_id="pulserisk.project_code_rag_golden",
        version="repository-fixture-v1",
        path=cases_path.relative_to(PROJECT_ROOT),
        data_origin="curated_repository_questions",
    )
    case_status = "passed" if outcomes else "not_evaluable"
    case_reason = None if outcomes else "No golden questions were evaluated."
    metrics = {
        "recall_at_5_files": metric(
            fmean(file_recalls) if file_recalls else None,
            definition="Mean per-query Recall@5 over expected repository files.",
            sample_count=len(file_recalls),
            status="passed" if file_recalls else "not_evaluable",
            reason=None if file_recalls else "No file labels were evaluated.",
        ),
        "recall_at_5_symbols": metric(
            fmean(symbol_recalls) if symbol_recalls else None,
            definition="Mean per-query Recall@5 over expected source symbols.",
            sample_count=len(symbol_recalls),
            status="passed" if symbol_recalls else "not_evaluable",
            reason=None if symbol_recalls else "No symbol labels were evaluated.",
        ),
        "mrr_files": metric(
            fmean(file_mrr) if file_mrr else None,
            definition="Mean reciprocal rank of the first relevant file.",
            sample_count=len(file_mrr),
            status="passed" if file_mrr else "not_evaluable",
            reason=None if file_mrr else "No file labels were evaluated.",
        ),
        "mrr_symbols": metric(
            fmean(symbol_mrr) if symbol_mrr else None,
            definition="Mean reciprocal rank of the first relevant symbol.",
            sample_count=len(symbol_mrr),
            status="passed" if symbol_mrr else "not_evaluable",
            reason=None if symbol_mrr else "No symbol labels were evaluated.",
        ),
        "correct_file_case_rate": metric(
            file_case_hits / len(outcomes) if outcomes else None,
            definition=(
                "Fraction of golden questions with at least one expected "
                "file in the top five."
            ),
            sample_count=len(outcomes),
            status=case_status,
            reason=case_reason,
        ),
        "correct_symbol_case_rate": metric(
            symbol_case_hits / len(outcomes) if outcomes else None,
            definition=(
                "Fraction of golden questions with at least one expected "
                "symbol in the top five."
            ),
            sample_count=len(outcomes),
            status=case_status,
            reason=case_reason,
        ),
        "line_range_accuracy": metric(
            None,
            definition="Exact expected source line-range match.",
            status="not_evaluable",
            reason=(
                "The golden dataset does not provide manually verified "
                "target line ranges."
            ),
        ),
        "assistant_citation_accuracy": metric(
            None,
            definition="Citation correctness in final assistant answers.",
            status="not_evaluable",
            reason=(
                "This command evaluates retrieval outputs, not generated "
                "assistant answers."
            ),
        ),
    }
    report = build_report(
        evaluation_name="project-code-rag-live",
        datasets=[dataset],
        configuration={
            "top_k": 5,
            "retrieval_limit": 10,
            "embedding_model": embedder.model_name,
        },
        sample_counts={
            "queries": len(cases),
            "retrieved_results": sum(
                len(item["retrieved_source_refs"]) for item in outcomes
            ),
        },
        metrics=metrics,
        model_metadata={"embedding_model": embedder.model_name},
        commit_sha=git_commit_sha(PROJECT_ROOT),
        limitations=[
            "Results measure this indexed project corpus only.",
            (
                "Correct answer semantics are approximated by curated "
                "file and symbol relevance labels."
            ),
            (
                "Line-range and final-answer citation accuracy remain "
                "not evaluable without corresponding labels."
            ),
        ],
    )
    report["results"] = outcomes
    destination = output or (
        PROJECT_ROOT
        / "evals"
        / "reports"
        / f"project-code-rag-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    )
    if not destination.is_absolute():
        destination = PROJECT_ROOT / destination
    write_report_atomic(report, destination)
    return {"report": destination, "metrics": metrics, "case_count": len(outcomes)}


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = await run(args.output)
    print(json.dumps({
        "report": result["report"].as_posix(),
        "case_count": result["case_count"],
        "metrics": result["metrics"],
    }, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
