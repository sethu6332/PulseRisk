"""Evaluate approved research RAG against curated document and section labels."""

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
from pulserisk.retrieval.indexing import discover_approved_research_documents
from pulserisk.storage.database import SessionFactory, close_database

DEFAULT_DATASET = (
    PROJECT_ROOT / "evals" / "research_retrieval_curated.template.json"
)


def load_dataset(path: Path) -> dict[str, Any]:
    dataset = json.loads(path.read_text(encoding="utf-8"))
    if dataset.get("data_origin") != "curated_human_verified":
        raise ValueError(
            "Research RAG evaluation requires data_origin='curated_human_verified'."
        )
    if not dataset.get("dataset_id") or not dataset.get("version"):
        raise ValueError("Dataset requires dataset_id and version.")
    cases = dataset.get("cases")
    if not isinstance(cases, list):
        raise ValueError("Dataset cases must be a list.")
    for index, case in enumerate(cases):
        for field in ("case_id", "query", "relevant_documents"):
            if field not in case:
                raise ValueError(f"Case {index} is missing {field}.")
        if "relevant_sections" not in case:
            raise ValueError(
                f"Case {case['case_id']} must contain relevant_sections."
            )
    return dataset


def _evaluate_cases(evaluated: list[dict[str, Any]]) -> dict[str, Any]:
    document_recalls = []
    document_mrrs = []
    section_recalls = []
    section_mrrs = []
    resolved = 0
    returned = 0
    cited_refs: set[str] = set()
    citation_cases = 0
    cited_count = 0
    valid_citation_count = 0
    invalid_citations: set[str] = set()
    results = []

    for case in evaluated:
        response = case["response"]
        actual_documents = [
            item.document_path
            for item in response.results
            if item.document_path is not None
        ]
        actual_sections = [item.source_key for item in response.results]
        retrieved_refs = [
            item.source_reference for item in response.results
        ]
        document_metric = ranked_metrics(
            case["relevant_documents"],
            actual_documents,
            k=5,
        )
        section_metric = ranked_metrics(
            case["relevant_sections"],
            actual_sections,
            k=5,
        )
        if document_metric["status"] != "not_evaluable":
            document_recalls.append(document_metric["recall_at_k"])
            document_mrrs.append(document_metric["mrr"])
        if section_metric["status"] != "not_evaluable":
            section_recalls.append(section_metric["recall_at_k"])
            section_mrrs.append(section_metric["mrr"])

        integrity = validate_retrieved_source_references(
            response.results,
            expected_source_type="document",
        )
        resolved += integrity["valid_count"]
        returned += integrity["result_count"]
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
            "expected_documents": case["relevant_documents"],
            "retrieved_documents": actual_documents[:5],
            "expected_sections": case["relevant_sections"],
            "retrieved_sections": actual_sections[:5],
            "document_recall_at_5": document_metric["recall_at_k"],
            "document_mrr": document_metric["mrr"],
            "section_recall_at_5": section_metric["recall_at_k"],
            "section_mrr": section_metric["mrr"],
            "source_reference_integrity": integrity,
        })

    citation_precision = (
        valid_citation_count / cited_count if cited_count else None
    )
    citation_validity = not invalid_citations if cited_count else None
    return {
        "metrics": {
            "recall_at_5_documents": (
                fmean(document_recalls) if document_recalls else None
            ),
            "mrr_documents": fmean(document_mrrs) if document_mrrs else None,
            "recall_at_5_sections": (
                fmean(section_recalls) if section_recalls else None
            ),
            "mrr_sections": fmean(section_mrrs) if section_mrrs else None,
            "source_reference_resolution_rate": (
                resolved / returned if returned else None
            ),
            "citation_precision": citation_precision,
            "citation_validity": citation_validity,
        },
        "counts": {
            "cases": len(evaluated),
            "document_labelled_cases": len(document_recalls),
            "section_labelled_cases": len(section_recalls),
            "retrieved_results": returned,
            "resolved_source_references": resolved,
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
    documents = discover_approved_research_documents(project_root=PROJECT_ROOT)
    cases = dataset["cases"]
    descriptor = describe_dataset(
        dataset_id=dataset["dataset_id"],
        version=dataset["version"],
        path=dataset_path.resolve(),
        data_origin=dataset["data_origin"],
    )
    evaluation = None
    embedder = None

    if documents and cases:
        embedder = OllamaEmbeddingProvider()
        try:
            async with SessionFactory() as session:
                evaluated_cases = []
                for case in cases:
                    response = await hybrid_historical_search(
                        session,
                        embedder,
                        symbol="BTCUSDT",
                        query=case["query"],
                        source_types=("document",),
                        limit=10,
                    )
                    evaluated_cases.append({**case, "response": response})
            evaluation = _evaluate_cases(evaluated_cases)
        finally:
            await close_database()

    values = evaluation["metrics"] if evaluation else {}
    counts = evaluation["counts"] if evaluation else {
        "cases": len(cases),
        "document_labelled_cases": 0,
        "section_labelled_cases": 0,
        "retrieved_results": 0,
        "resolved_source_references": 0,
        "citation_labelled_cases": 0,
    }
    empty_corpus = not documents
    empty_labels = not cases
    def reason_for(metric_name: str) -> str | None:
        if empty_corpus:
            return (
                "The approved research directory currently contains no "
                "Markdown/text documents."
            )
        if empty_labels:
            return "No manually verified document/section relevance labels exist."
        if metric_name in {"citation_precision", "citation_validity"}:
            if counts["citation_labelled_cases"] == 0:
                return (
                    "No manually verified assistant citation references "
                    "are included in the dataset."
                )
        if values.get(metric_name) is None:
            return "No results were retrieved for the labelled research queries."
        return None

    definitions = {
        "recall_at_5_documents": (
            "Mean Recall@5 over manually verified relevant approved research documents."
        ),
        "mrr_documents": (
            "Mean reciprocal rank of the first relevant approved research document."
        ),
        "recall_at_5_sections": (
            "Mean Recall@5 over manually verified relevant document sections/chunks."
        ),
        "mrr_sections": (
            "Mean reciprocal rank of the first relevant document section/chunk."
        ),
        "source_reference_resolution_rate": (
            "Fraction of retrieved document chunks whose source reference, "
            "document path and chunk source key agree."
        ),
        "citation_precision": (
            "Precision of manually supplied assistant citation references "
            "against the retrieved document source registry."
        ),
        "citation_validity": (
            "Whether every manually supplied assistant citation resolves to "
            "a retrieved approved document."
        ),
    }
    metrics = {
        name: metric(
            values.get(name),
            definition=definition,
            status=(
                "passed" if values.get(name) is not None
                else "not_evaluable"
            ),
            reason=reason_for(name),
            sample_count=counts["cases"],
        )
        for name, definition in definitions.items()
    }
    report = build_report(
        evaluation_name="approved-research-rag-live",
        datasets=[descriptor],
        configuration={
            "source_types": ["document"],
            "retrieval_limit": 10,
            "metric_k": 5,
            "embedding_model": embedder.model_name if embedder else None,
        },
        sample_counts={
            **counts,
            "approved_document_count": len(documents),
        },
        metrics=metrics,
        model_metadata={
            "embedding_provider": "ollama" if embedder else None,
            "embedding_model": embedder.model_name if embedder else None,
        },
        commit_sha=git_commit_sha(PROJECT_ROOT),
        missing_data=(
            [{
                "corpus": "approved_research",
                "reason": "No approved research documents are present.",
            }]
            if empty_corpus
            else []
        ),
        limitations=[
            (
                "Semantic retrieval returns ranked candidates; it has no "
                "relevance cutoff. No-relevant-document abstention cannot be "
                "measured until negative labels and a retrieval threshold are defined."
            ),
            (
                "Assistant citation precision requires manually labelled "
                "citations from generated answers."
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
        / f"research-rag-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    )
    if not output.is_absolute():
        output = PROJECT_ROOT / output
    await run(args.dataset, output)


if __name__ == "__main__":
    asyncio.run(main())
