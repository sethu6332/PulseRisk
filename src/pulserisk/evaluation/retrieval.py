"""Deterministic ranking and citation metrics for independent RAG corpora."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def ranked_metrics(
    relevant_sources: Iterable[str],
    retrieved_sources: Iterable[str],
    *,
    k: int = 5,
) -> dict[str, Any]:
    relevant = {str(item) for item in relevant_sources}
    ranked = [str(item) for item in retrieved_sources]
    if k < 1:
        raise ValueError("k must be positive.")
    if not relevant:
        return {
            "recall_at_k": None,
            "mrr": None,
            "first_relevant_rank": None,
            "status": "not_evaluable",
            "reason": "No verified relevant-source labels were provided.",
        }
    hits = [index for index, item in enumerate(ranked[:k], 1) if item in relevant]
    ranks = [index for index, item in enumerate(ranked, 1) if item in relevant]
    return {
        "recall_at_k": len(set(ranked[:k]) & relevant) / len(relevant),
        "mrr": 1.0 / ranks[0] if ranks else 0.0,
        "first_relevant_rank": ranks[0] if ranks else None,
        "relevant_hits_at_k": len(hits),
        "relevant_source_count": len(relevant),
        "retrieved_count": len(ranked),
        "status": "passed",
    }


def citation_metrics(
    retrieved_source_refs: Iterable[str],
    cited_source_refs: Iterable[str],
) -> dict[str, Any]:
    known = {str(item) for item in retrieved_source_refs}
    cited = [str(item) for item in cited_source_refs]
    unique_cited = set(cited)
    valid = unique_cited & known
    invalid = unique_cited - known
    precision = len(valid) / len(unique_cited) if unique_cited else None
    return {
        "citation_precision": precision,
        "citation_validity": len(invalid) == 0,
        "cited_count": len(unique_cited),
        "valid_citation_count": len(valid),
        "invalid_citations": sorted(invalid),
        "status": (
            "not_evaluable" if not cited
            else ("passed" if not invalid else "failed")
        ),
    }


def evaluate_project_case(
    case: dict[str, Any],
    retrieved: list[dict[str, Any]],
    *,
    k: int = 5,
) -> dict[str, Any]:
    expected_files = set(case.get("files", []))
    expected_symbols = set(case.get("symbols", []))
    top = retrieved[:k]
    actual_files = [item.get("file_path", "") for item in retrieved]
    actual_symbols = [item.get("symbol", "").split(".")[-1] for item in retrieved]
    source_refs = [item.get("source_ref", "") for item in top]
    file_metric = ranked_metrics(expected_files, actual_files, k=k)
    symbol_metric = ranked_metrics(expected_symbols, actual_symbols, k=k)
    return {
        "question": case["question"],
        "file_recall_at_k": file_metric["recall_at_k"],
        "file_mrr": file_metric["mrr"],
        "symbol_recall_at_k": symbol_metric["recall_at_k"],
        "symbol_mrr": symbol_metric["mrr"],
        "expected_files": sorted(expected_files),
        "retrieved_files": actual_files[:k],
        "expected_symbols": sorted(expected_symbols),
        "retrieved_symbols": actual_symbols[:k],
        "retrieved_source_refs": source_refs,
        "line_range_metric": {
            "value": None,
            "status": "not_evaluable",
            "reason": (
                "The project-code golden dataset does not contain "
                "verified line ranges."
            ),
        },
    }


def evaluate_query_cases(
    cases: list[dict[str, Any]],
    retrieved_by_query: dict[str, list[str]],
    *,
    k: int = 5,
) -> dict[str, Any]:
    outcomes = []
    recalls = []
    reciprocal_ranks = []
    for case in cases:
        query = case["query"]
        result = ranked_metrics(
            case.get("relevant_sources", []),
            retrieved_by_query.get(query, []),
            k=k,
        )
        outcomes.append({"query": query, **result})
        if result["status"] != "not_evaluable":
            recalls.append(result["recall_at_k"])
            reciprocal_ranks.append(result["mrr"])
    count = len(recalls)
    return {
        "case_count": len(cases),
        "evaluable_case_count": count,
        "mean_recall_at_k": sum(recalls) / count if count else None,
        "mrr": sum(reciprocal_ranks) / count if count else None,
        "status": "passed" if count else "not_evaluable",
        "results": outcomes,
    }


def validate_retrieved_source_references(
    results: Iterable[Any],
    *,
    expected_source_type: str,
) -> dict[str, Any]:
    """Validate source-reference identity against returned persisted-record metadata."""
    if expected_source_type not in {"incident", "document", "project_code"}:
        raise ValueError("Unsupported source type.")

    errors: list[dict[str, str]] = []
    seen_keys: set[str] = set()
    result_count = 0
    for item in results:
        result_count += 1
        source_type = str(getattr(item, "source_type", ""))
        source_key = str(getattr(item, "source_key", ""))
        source_reference = str(
            getattr(item, "source_reference", getattr(item, "source_ref", ""))
        )
        if not source_key or not source_reference:
            errors.append({"code": "missing_source_identity", "source_key": source_key})
        if source_key in seen_keys:
            errors.append({"code": "duplicate_source_key", "source_key": source_key})
        seen_keys.add(source_key)
        if source_type != expected_source_type:
            errors.append({
                "code": "unexpected_source_type",
                "source_key": source_key,
            })

        if expected_source_type == "incident":
            incident_id = getattr(item, "incident_id", None)
            if incident_id is None or source_reference != f"incident:{incident_id}":
                errors.append({
                    "code": "incident_reference_mismatch",
                    "source_key": source_key,
                })
        elif expected_source_type == "document":
            document_path = getattr(item, "document_path", None)
            if (
                not document_path
                or source_reference != f"document:{document_path}"
                or not source_key.startswith(f"document:{document_path}:")
            ):
                errors.append({
                    "code": "document_reference_mismatch",
                    "source_key": source_key,
                })
        elif expected_source_type == "project_code":
            file_path = getattr(item, "file_path", None)
            if (
                not file_path
                or not source_reference.startswith("code:")
                or not getattr(item, "symbol", None)
                or not getattr(item, "start_line", None)
                or not getattr(item, "end_line", None)
            ):
                errors.append({
                    "code": "project_code_reference_mismatch",
                    "source_key": source_key,
                })

    return {
        "result_count": result_count,
        "valid_count": result_count - len(errors),
        "invalid_count": len(errors),
        "validity_rate": (
            (result_count - len(errors)) / result_count
            if result_count
            else None
        ),
        "valid": not errors,
        "errors": errors,
    }


def evaluate_ranked_source_case(
    *,
    query: str,
    relevant_sources: Iterable[str],
    retrieved_sources: Iterable[str],
    k: int = 5,
) -> dict[str, Any]:
    """Standard Recall@k and MRR result for an independently labelled query."""
    result = ranked_metrics(relevant_sources, retrieved_sources, k=k)
    return {"query": query, **result}
