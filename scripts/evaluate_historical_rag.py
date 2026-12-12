"""Evaluate the live historical-incident RAG corpus against curated labels."""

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
from pulserisk.evaluation.retrieval import (
    citation_metrics,
    ranked_metrics,
    validate_retrieved_source_references,
)
from pulserisk.retrieval.embeddings import OllamaEmbeddingProvider
from pulserisk.retrieval.hybrid import hybrid_historical_search
from pulserisk.storage.database import SessionFactory, close_database

DEFAULT_DATASET = (
    PROJECT_ROOT / "evals" / "historical_retrieval_curated.template.json"
)


def load_dataset(path: Path) -> dict[str, Any]:
    dataset = json.loads(path.read_text(encoding="utf-8"))
    if dataset.get("data_origin") != "curated_human_verified":
        raise ValueError(
            "Historical live retrieval evaluation requires "
            "data_origin='curated_human_verified'."
        )
    if not dataset.get("dataset_id") or not dataset.get("version"):
        raise ValueError("Dataset requires dataset_id and version.")
    cases = dataset.get("cases")
    if not isinstance(cases, list):
        raise ValueError("Dataset cases must be a list.")
    for index, case in enumerate(cases):
        for field in ("case_id", "symbol", "query", "relevant_sources"):
            if field not in case:
                raise ValueError(f"Case {index} is missing {field}.")
        for source_ref in case["relevant_sources"]:
            prefix, separator, value = str(source_ref).partition(":")
            if prefix != "incident" or not separator or not value.isdigit():
                raise ValueError(
                    f"Case {case['case_id']} source refs must be real "
                    "incident:<integer-id> references."
                )
    return dataset


def _incident_ids(source_refs: list[str]) -> list[str]:
    return [reference.split(":", 1)[1] for reference in source_refs]


def _case_metrics(cases: list[dict[str, Any]]) -> dict[str, Any]:
    ref_recalls = []
    ref_mrrs = []
    id_recalls = []
    id_mrrs = []
    case_hits = 0
    resolved = 0
    returned = 0
    cited_refs: set[str] = set()
    citation_cases = 0
    cited_count = 0
    valid_citation_count = 0
    invalid_citations: set[str] = set()
    results = []

    for case in cases:
        response = case["response"]
        retrieved_refs = [
            item.source_reference for item in response.results
        ]
        retrieved_ids = [
            str(item.incident_id)
            for item in response.results
            if item.incident_id is not None
        ]
        expected_refs = [str(item) for item in case["relevant_sources"]]
        expected_ids = _incident_ids(expected_refs)

        ref_metric = ranked_metrics(expected_refs, retrieved_refs, k=5)
        id_metric = ranked_metrics(expected_ids, retrieved_ids, k=5)
        if ref_metric["status"] != "not_evaluable":
            ref_recalls.append(ref_metric["recall_at_k"])
            ref_mrrs.append(ref_metric["mrr"])
            case_hits += int(bool(set(expected_refs) & set(retrieved_refs)))
        if id_metric["status"] != "not_evaluable":
            id_recalls.append(id_metric["recall_at_k"])
            id_mrrs.append(id_metric["mrr"])

        integrity = validate_retrieved_source_references(
            response.results,
            expected_source_type="incident",
        )
        returned += integrity["result_count"]
        resolved += integrity["valid_count"]
        if case.get("cited_source_refs") is not None:
            citation_cases += 1
            case_citations = citation_metrics(
                retrieved_refs,
                [str(item) for item in case["cited_source_refs"]],
            )
            cited_count += case_citations["cited_count"]
            valid_citation_count += case_citations["valid_citation_count"]
            invalid_citations.update(case_citations["invalid_citations"])

        results.append({
            "case_id": case["case_id"],
            "query": case["query"],
            "expected_sources": expected_refs,
            "retrieved_sources": retrieved_refs,
            "expected_incident_ids": expected_ids,
            "retrieved_incident_ids": retrieved_ids,
            "recall_at_5": ref_metric["recall_at_k"],
            "mrr": ref_metric["mrr"],
            "incident_id_recall_at_5": id_metric["recall_at_k"],
            "incident_id_mrr": id_metric["mrr"],
            "source_reference_integrity": integrity,
        })

    citation_precision = (
        valid_citation_count / cited_count if cited_count else None
    )
    citation_validity = (
        not invalid_citations if cited_count else None
    )
    count = len(ref_recalls)
    id_count = len(id_recalls)
    return {
        "metrics": {
            "recall_at_5": sum(ref_recalls) / count if count else None,
            "mrr": sum(ref_mrrs) / count if count else None,
            "incident_id_recall_at_5": (
                sum(id_recalls) / id_count if id_count else None
            ),
            "incident_id_mrr": (
                sum(id_mrrs) / id_count if id_count else None
            ),
            "correct_incident_case_rate": (
                case_hits / count if count else None
            ),
            "source_reference_resolution_rate": (
                resolved / returned if returned else None
            ),
            "citation_precision": citation_precision,
            "citation_validity": citation_validity,
        },
        "counts": {
            "cases": len(cases),
            "evaluable_cases": count,
            "retrieved_incident_references": returned,
            "resolved_incident_references": resolved,
            "citation_labelled_cases": citation_cases,
        },
        "results": results,
        "citation_diagnostics": {
            "citation_precision": citation_precision,
            "citation_validity": citation_validity,
            "cited_count": cited_count,
            "valid_citation_count": valid_citation_count,
            "invalid_citations": sorted(invalid_citations),
        },
    }


async def run(dataset_path: Path, output_path: Path) -> Path:
    dataset = load_dataset(dataset_path)
    descriptor = describe_dataset(
        dataset_id=dataset["dataset_id"],
        version=dataset["version"],
        path=dataset_path.resolve(),
        data_origin=dataset["data_origin"],
    )
    cases = dataset["cases"]
    evaluation = None
    embedder = None

    if cases:
        embedder = OllamaEmbeddingProvider()
        try:
            async with SessionFactory() as session:
                evaluated_cases = []
                for case in cases:
                    response = await hybrid_historical_search(
                        session,
                        embedder,
                        symbol=case["symbol"],
                        query=case["query"],
                        source_types=("incident",),
                        limit=10,
                    )
                    evaluated_cases.append({**case, "response": response})
            evaluation = _case_metrics(evaluated_cases)
        finally:
            await close_database()

    values = evaluation["metrics"] if evaluation else {}
    counts = evaluation["counts"] if evaluation else {
        "cases": 0,
        "evaluable_cases": 0,
        "retrieved_incident_references": 0,
        "resolved_incident_references": 0,
        "citation_labelled_cases": 0,
    }
    reason = (
        None
        if cases
        else (
            "The curated historical retrieval template has no manually "
            "verified incident relevance labels."
        )
    )
    metrics = {
        name: metric(
            values.get(name),
            definition=definition,
            status=(
                "passed"
                if values.get(name) is not None
                else "not_evaluable"
            ),
            reason=reason or (
                None if values.get(name) is not None
                else "No labelled or retrieved evidence was available."
            ),
            sample_count=counts["evaluable_cases"],
        )
        for name, definition in {
            "recall_at_5": (
                "Mean Recall@5 over manually verified relevant historical "
                "incident source references."
            ),
            "mrr": (
                "Mean reciprocal rank of the first manually verified "
                "relevant historical incident."
            ),
            "incident_id_recall_at_5": (
                "Recall@5 over exact persisted incident IDs, independent "
                "of summary wording."
            ),
            "incident_id_mrr": (
                "Mean reciprocal rank of the first exact relevant incident ID."
            ),
            "correct_incident_case_rate": (
                "Fraction of labelled questions retrieving at least one "
                "expected incident in the top five."
            ),
            "source_reference_resolution_rate": (
                "Fraction of retrieved incident results whose source type, "
                "incident ID and incident:<id> reference agree."
            ),
            "citation_precision": (
                "Precision of manually supplied cited source references "
                "against references retrieved for the corresponding cases."
            ),
            "citation_validity": (
                "Whether every manually supplied citation exists in the "
                "retrieved incident source registry."
            ),
        }.items()
    }
    # Citation metrics require explicit answer-level citations in the labels.
    if counts["citation_labelled_cases"] == 0:
        for key in ("citation_precision", "citation_validity"):
            metrics[key] = metric(
                None,
                definition=metrics[key]["definition"],
                status="not_evaluable",
                reason=(
                    "The curated dataset contains no manually verified "
                    "assistant citation references."
                ),
                sample_count=0,
            )

    report = build_report(
        evaluation_name="historical-incident-rag-live",
        datasets=[descriptor],
        configuration={
            "source_types": ["incident"],
            "retrieval_limit": 10,
            "metric_k": 5,
            "embedding_model": embedder.model_name if embedder else None,
        },
        sample_counts=counts,
        metrics=metrics,
        model_metadata={
            "embedding_provider": "ollama" if embedder else None,
            "embedding_model": embedder.model_name if embedder else None,
        },
        feature_version=None,
        commit_sha=git_commit_sha(PROJECT_ROOT),
        missing_data=(
            []
            if cases
            else [{
                "corpus": "historical_incidents",
                "reason": (
                    "No manually verified historical retrieval examples "
                    "are currently provided."
                ),
            }]
        ),
        limitations=[
            (
                "A curated relevance set is required; synthetic fixture "
                "rankings are not used as a production retrieval benchmark."
            ),
            (
                "Assistant citation precision requires manually labelled "
                "citations from generated investigation answers."
            ),
        ],
    )
    if evaluation is not None:
        report["results"] = evaluation["results"]
        report["citation_diagnostics"] = evaluation["citation_diagnostics"]

    destination = write_report_atomic(report, output_path)
    print(destination.as_posix())
    return destination


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or (
        PROJECT_ROOT
        / "evals"
        / "reports"
        / f"historical-rag-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    )
    if not output.is_absolute():
        output = PROJECT_ROOT / output
    await run(args.dataset, output)


if __name__ == "__main__":
    asyncio.run(main())
