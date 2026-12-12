"""Validate versioned evaluation dataset metadata and fixture structure."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASETS = (
    "detection_synthetic_v1.json",
    "calibration_synthetic_v1.json",
    "incidents_synthetic_v1.json",
    "historical_retrieval_golden.json",
    "research_retrieval_golden.json",
    "llm_safety_cases.json",
)


def main() -> None:
    validated = []
    for filename in DATASETS:
        path = ROOT / "evals" / filename
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in ("dataset_id", "version", "data_origin"):
            if not data.get(key):
                raise SystemExit(f"{filename}: missing non-empty {key}")
        if filename == "detection_synthetic_v1.json":
            if not isinstance(data.get("seed"), int) or data["seed"] < 0:
                raise SystemExit(f"{filename}: synthetic dataset requires a non-negative seed")
            if data.get("data_origin") != "synthetic":
                raise SystemExit(f"{filename}: data_origin must be synthetic")
        elif filename == "calibration_synthetic_v1.json":
            if data.get("data_origin") != "synthetic" or data.get("sample_count", 0) <= 0:
                raise SystemExit(f"{filename}: invalid synthetic score generator metadata")
        elif filename == "incidents_synthetic_v1.json":
            if data.get("data_origin") != "synthetic" or not data.get("alerts") or not data.get("expected_groups"):
                raise SystemExit(f"{filename}: missing synthetic grouping fixtures")
        elif filename == "historical_retrieval_golden.json":
            for case in data.get("cases", []):
                if not case.get("query") or not isinstance(case.get("relevant_sources"), list):
                    raise SystemExit(f"{filename}: malformed retrieval case")
        elif filename == "research_retrieval_golden.json":
            if data.get("corpus_status") == "empty" and data.get("documents"):
                raise SystemExit(f"{filename}: empty corpus cannot list documents")
        elif filename == "llm_safety_cases.json":
            if not data.get("cases"):
                raise SystemExit(f"{filename}: no LLM safety fixtures")
        validated.append(filename)

    golden_path = ROOT / "evals" / "project_rag_golden.json"
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    if not isinstance(golden, list) or not golden:
        raise SystemExit("project_rag_golden.json must be a non-empty list")
    for index, case in enumerate(golden):
        if not case.get("question") or not case.get("files") or not case.get("symbols"):
            raise SystemExit(f"project_rag_golden.json case {index} is incomplete")
    print(json.dumps({"validated_datasets": validated + ["project_rag_golden.json"]}, indent=2))


if __name__ == "__main__":
    import json

    main()
