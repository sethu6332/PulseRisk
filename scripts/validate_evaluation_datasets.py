"""Validate versioned evaluation dataset metadata and fixture structure."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pulserisk.evaluation.security import secret_indicators

ROOT = Path(__file__).resolve().parents[1]
DATASETS = (
    "detection_synthetic_v1.json",
    "calibration_synthetic_v1.json",
    "incidents_synthetic_v1.json",
    "historical_retrieval_golden.json",
    "research_retrieval_golden.json",
    "llm_safety_cases.json",
    "historical_retrieval_curated.template.json",
    "research_retrieval_curated.template.json",
)


def validate_report(path: Path) -> None:
    content = path.read_text(encoding="utf-8")
    findings = secret_indicators(content, path=path.as_posix())
    if findings:
        raise SystemExit(
            f"Evaluation report contains secret indicators: {sorted(findings)}"
        )
    report = json.loads(content)
    required = {
        "schema_version", "evaluation_run_id", "evaluation_name", "generated_at",
        "git_commit_sha", "datasets", "configuration", "sample_counts", "metrics",
        "statuses", "missing_data", "known_limitations", "errors", "warnings",
    }
    if not required.issubset(report):
        missing = sorted(required - report.keys())
        raise SystemExit(f"Report missing fields: {missing}")
    if report["schema_version"] != "1.0":
        raise SystemExit("Unsupported evaluation report schema_version")
    for name, item in report["metrics"].items():
        if item.get("status") == "not_evaluable":
            if item.get("value") is not None or not item.get("reason"):
                raise SystemExit(
                    f"Metric {name} must be null with a reason when not_evaluable"
                )
        elif item.get("value") is None:
            raise SystemExit(
                f"Metric {name} has a null value without not_evaluable status"
            )
        if item.get("status") not in {"passed", "failed", "skipped", "not_evaluable"}:
            raise SystemExit(f"Metric {name} has an invalid status")
    for dataset in report["datasets"]:
        if not dataset.get("sha256") or not dataset.get("dataset_id"):
            raise SystemExit("Report dataset metadata is incomplete")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    validated = []
    for filename in DATASETS:
        path = ROOT / "evals" / filename
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in ("dataset_id", "version", "data_origin"):
            if not data.get(key):
                raise SystemExit(f"{filename}: missing non-empty {key}")
        if filename == "detection_synthetic_v1.json":
            if not isinstance(data.get("seed"), int) or data["seed"] < 0:
                raise SystemExit(
                    f"{filename}: synthetic dataset requires a non-negative seed"
                )
            if data.get("data_origin") != "synthetic":
                raise SystemExit(f"{filename}: data_origin must be synthetic")
        elif filename == "calibration_synthetic_v1.json":
            if (
                data.get("data_origin") != "synthetic"
                or data.get("sample_count", 0) <= 0
            ):
                raise SystemExit(
                    f"{filename}: invalid synthetic score generator metadata"
                )
        elif filename == "incidents_synthetic_v1.json":
            if (
                data.get("data_origin") != "synthetic"
                or not data.get("alerts")
                or not data.get("expected_groups")
                or not data.get("expected_episodes")
            ):
                raise SystemExit(
                    f"{filename}: missing synthetic grouping fixtures"
                )
        elif filename == "historical_retrieval_golden.json":
            for case in data.get("cases", []):
                if (
                    not case.get("query")
                    or not isinstance(case.get("relevant_sources"), list)
                ):
                    raise SystemExit(
                        f"{filename}: malformed retrieval case"
                    )
        elif filename == "research_retrieval_golden.json":
            if data.get("corpus_status") == "empty" and data.get("documents"):
                raise SystemExit(f"{filename}: empty corpus cannot list documents")
        elif filename == "llm_safety_cases.json":
            if not data.get("cases"):
                raise SystemExit(f"{filename}: no LLM safety fixtures")
        elif filename.endswith("_curated.template.json"):
            if data.get("data_origin") != "curated_human_verified":
                raise SystemExit(
                    f"{filename}: template must require human-verified labels"
                )
            if data.get("cases") != []:
                raise SystemExit(
                    f"{filename}: curated template must not invent labels"
                )
        validated.append(filename)

    golden_path = ROOT / "evals" / "project_rag_golden.json"
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    if not isinstance(golden, list) or not golden:
        raise SystemExit("project_rag_golden.json must be a non-empty list")
    for index, case in enumerate(golden):
        if not case.get("question") or not case.get("files") or not case.get("symbols"):
            raise SystemExit(f"project_rag_golden.json case {index} is incomplete")
    if args.report:
        validate_report(args.report)
    print(json.dumps({
        "validated_datasets": validated + ["project_rag_golden.json"],
        "report_validated": args.report.as_posix() if args.report else None,
    }, indent=2))


if __name__ == "__main__":
    main()
