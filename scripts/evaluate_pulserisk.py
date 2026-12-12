"""Run deterministic offline PulseRisk evaluation suites.

This command uses labelled synthetic fixtures only. It does not claim model
accuracy on real market observations or invoke Groq/Ollama.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pulserisk.evaluation.calibration import evaluate_calibration_sensitivity
from pulserisk.evaluation.detection import run_chronological_replay
from pulserisk.evaluation.incidents import evaluate_incident_grouping
from pulserisk.evaluation.llm import evaluate_cases
from pulserisk.evaluation.reporting import (
    build_report,
    describe_dataset,
    git_commit_sha,
    metric,
    package_version,
    write_report_atomic,
)
from pulserisk.evaluation.retrieval import evaluate_query_cases
from pulserisk.evaluation.security import (
    authenticate_trusted_proxy,
    scan_tracked_files,
    validate_production_auth_config,
)
from pulserisk.features.market_features import MarketFeatures

ROOT = Path(__file__).resolve().parents[1]


def load_dataset(name: str) -> tuple[Path, dict]:
    path = ROOT / "evals" / name
    data = json.loads(path.read_text(encoding="utf-8"))
    required = {"dataset_id", "version", "data_origin"}
    missing = required - data.keys()
    if missing:
        raise ValueError(f"{path.name} missing dataset metadata: {sorted(missing)}")
    return path, data


def synthetic_market_features(config: dict) -> list[MarketFeatures]:
    rng = random.Random(int(config["seed"]))
    start = datetime.fromisoformat(config["start_time"])
    if start.tzinfo is None or start.utcoffset() is None:
        raise ValueError("Synthetic dataset start_time must be timezone-aware.")
    observations = []
    count = int(config["observations_per_symbol"])
    gap_index = int(config["gap_after_observation"])
    gap_minutes = int(config["gap_minutes"])
    for index in range(count):
        for symbol in sorted(config["symbols"]):
            adjusted_index = index + (gap_minutes if index > gap_index else 0)
            timestamp = start + timedelta(minutes=adjusted_index)
            activity = 0.001 if index % 80 < 60 else 0.0035
            values = {
                "log_return_1m": rng.gauss(0, 0.001),
                "volatility_5m": abs(rng.gauss(activity, 0.0003)),
                "volatility_15m": abs(rng.gauss(activity, 0.00025)),
                "volatility_1h": abs(rng.gauss(activity, 0.0002)),
                "return_1h": rng.gauss(0, 0.004),
                "relative_volume_1m": rng.lognormvariate(0, 0.55),
                "volume_imbalance_1m": rng.uniform(-0.85, 0.85),
                "trade_count_ratio": rng.lognormvariate(0, 0.35),
            }
            observations.append(MarketFeatures(
                symbol=symbol,
                feature_time=timestamp,
                feature_version="synthetic-v1",
                **values,
            ))
    return observations


def synthetic_raw_scores(config: dict) -> list[float]:
    rng = random.Random(int(config["seed"]))
    scores = []
    for index in range(int(config["sample_count"])):
        if index % 23 == 0:
            scores.append(0.85 + rng.random() * 0.15)
        else:
            scores.append(rng.betavariate(2, 5))
    return scores


def tracked_files() -> list[Path]:
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    values = result.stdout.decode("utf-8", errors="replace").split("\0")
    return [ROOT / item for item in values if item and (ROOT / item).is_file()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    datasets = {
        name: load_dataset(name)
        for name in (
            "detection_synthetic_v1.json",
            "calibration_synthetic_v1.json",
            "incidents_synthetic_v1.json",
            "historical_retrieval_golden.json",
            "research_retrieval_golden.json",
            "llm_safety_cases.json",
        )
    }
    detection_path, detection_data = datasets["detection_synthetic_v1.json"]
    calibration_path, calibration_data = datasets["calibration_synthetic_v1.json"]
    incident_path, incident_data = datasets["incidents_synthetic_v1.json"]
    history_path, history_data = datasets["historical_retrieval_golden.json"]
    research_path, research_data = datasets["research_retrieval_golden.json"]
    llm_path, llm_data = datasets["llm_safety_cases.json"]

    replay = run_chronological_replay(
        synthetic_market_features(detection_data)
    )
    raw_scores = synthetic_raw_scores(calibration_data)
    calibration_contexts = [
        {
            "symbol": "BTCUSDT" if index % 2 == 0 else "ETHUSDT",
            "regime": (
                "quiet" if index % 4 == 0
                else "normal" if index % 4 == 1
                else "elevated" if index % 4 == 2
                else "extreme"
            ),
        }
        for index in range(len(raw_scores))
    ]
    calibration = evaluate_calibration_sensitivity(
        raw_scores,
        thresholds=(0.95, 0.975, 0.99, 0.995),
        window_sizes=(100, 500, 1000),
        minimum_samples=(50, 100, 200),
        production_threshold=0.99,
        contexts=calibration_contexts,
    )
    incidents = evaluate_incident_grouping(
        incident_data["alerts"],
        expected_groups=incident_data["expected_groups"],
        expected_episodes=incident_data.get("expected_episodes"),
        max_gap_seconds=incident_data["max_gap_seconds"],
    )
    historical = evaluate_query_cases(
        history_data["cases"],
        history_data["fixture_rankings"],
        k=5,
    )
    llm = evaluate_cases(llm_data["cases"])

    security_findings = scan_tracked_files(tracked_files(), ROOT)
    unauthenticated_rejected = False
    try:
        validate_production_auth_config({
            "PULSERISK_ENV": "production",
            "PULSERISK_AUTH_MODE": "trusted_proxy",
        })
    except RuntimeError:
        unauthenticated_rejected = True
    authenticated_principal, role = authenticate_trusted_proxy(
        {
            "x-pulserisk-proxy-token": "fixture-secret",
            "x-pulserisk-user": "evaluation-user",
            "x-pulserisk-role": "admin",
        },
        {
            "PULSERISK_ENV": "production",
            "PULSERISK_AUTH_MODE": "trusted_proxy",
            "PULSERISK_TRUSTED_PROXY_SECRET": "fixture-secret",
        },
    )
    production_auth_policy_passed = (
        unauthenticated_rejected
        and authenticated_principal == "evaluation-user"
        and role == "admin"
    )

    descriptor = [
        describe_dataset(
            dataset_id=data["dataset_id"],
            version=data["version"],
            path=path.relative_to(ROOT),
            data_origin=data["data_origin"],
        )
        for path, data in datasets.values()
    ]
    metrics = {
        "synthetic_detection_observation_count": metric(
            replay["sample_counts"]["observations"],
            definition=(
                "Number of deterministic synthetic feature "
                "observations replayed."
            ),
            sample_count=replay["sample_counts"]["observations"],
        ),
        "synthetic_detection_scored_observation_count": metric(
            replay["sample_counts"]["scored_observations"],
            definition=(
                "Observations for which the existing online detector "
                "emitted a raw score."
            ),
            sample_count=replay["sample_counts"]["observations"],
        ),
        "synthetic_detection_frequency_by_regime": metric(
            replay["regime_summary"],
            definition=(
                "Per-regime alert rate per scored observation using "
                "documented fixed volatility regime boundaries."
            ),
            sample_count=replay["sample_counts"]["scored_observations"],
            status=(
                "passed"
                if replay["sample_counts"]["scored_observations"]
                else "not_evaluable"
            ),
            reason=(
                None
                if replay["sample_counts"]["scored_observations"]
                else "No synthetic observations received a score."
            ),
        ),
        "synthetic_detection_alert_count": metric(
            replay["sample_counts"]["alerts"],
            definition=(
                "Calibrated threshold alerts produced by the "
                "configured synthetic replay."
            ),
            sample_count=replay["sample_counts"]["scored_observations"],
        ),
        "synthetic_calibration_scenario_count": metric(
            len(calibration["scenarios"]),
            definition=(
                "Valid combinations of calibration window and "
                "minimum sample count."
            ),
            sample_count=calibration_data["sample_count"],
        ),
        "synthetic_incident_grouping_exact_match": metric(
            incidents["synthetic_exact_group_match"],
            definition=(
                "Exact agreement with synthetic expected incident groups; "
                "not production incident accuracy."
            ),
            sample_count=incidents["alert_count"],
            status="passed" if incidents["synthetic_exact_group_match"] else "failed",
        ),
        "synthetic_incident_boundary_exact_match": metric(
            incidents["synthetic_boundary_evaluation"]["exact_boundary_match"]
            if "synthetic_boundary_evaluation" in incidents
            else None,
            definition=(
                "Exact synthetic incident boundary, duration, severity and "
                "alert membership match; not production incident accuracy."
            ),
            sample_count=incidents["episode_count"],
            status=(
                "passed"
                if incidents.get("synthetic_boundary_evaluation", {}).get(
                    "exact_boundary_match"
                )
                else "failed"
            ),
        ),
        "synthetic_historical_retrieval_recall_at_5": metric(
            historical["mean_recall_at_k"],
            definition=(
                "Mean Recall@5 for synthetic fixture rankings only; "
                "not a measured retrieval corpus."
            ),
            sample_count=historical["evaluable_case_count"],
            status="passed" if historical["status"] == "passed" else "not_evaluable",
            reason=(
                None if historical["status"] == "passed"
                else "Synthetic retrieval fixture lacks evaluable labels."
            ),
        ),
        "synthetic_historical_retrieval_mrr": metric(
            historical["mrr"],
            definition=(
                "Mean reciprocal rank for synthetic fixture rankings only; "
                "not production retrieval quality."
            ),
            sample_count=historical["evaluable_case_count"],
            status="passed" if historical["status"] == "passed" else "not_evaluable",
            reason=(
                None if historical["status"] == "passed"
                else "No evaluable synthetic query labels."
            ),
        ),
        "deterministic_llm_guard_fixture_pass_rate": metric(
            llm["pass_rate"],
            definition=(
                "Pass rate of deterministic citation, abstention and "
                "prompt-injection fixture checks; not live LLM answer quality."
            ),
            sample_count=llm["case_count"],
            status="passed" if llm["failed"] == 0 else "failed",
        ),
        "production_auth_policy_fixture": metric(
            production_auth_policy_passed,
            definition=(
                "Production startup rejects a missing proxy secret and "
                "accepts a matching trusted-proxy identity fixture."
            ),
            status="passed" if production_auth_policy_passed else "failed",
            sample_count=1,
        ),
        "tracked_secret_indicator_scan": metric(
            len(security_findings) == 0,
            definition=(
                "Static scan of tracked files for common provider-token "
                "patterns and tracked .env files; it does not scan Git history."
            ),
            status="passed" if not security_findings else "failed",
            sample_count=len(tracked_files()),
            reason=json.dumps(security_findings) if security_findings else None,
        ),
        "project_code_rag_recall_at_5": metric(
            None,
            definition=(
                "Recall@5 against evals/project_rag_golden.json using "
                "the indexed repository-code corpus."
            ),
            status="not_evaluable",
            reason=(
                "Requires the live PostgreSQL index and local Ollama; "
                "run scripts/evaluate_project_rag.py."
            ),
        ),
        "historical_incident_production_recall_at_5": metric(
            None,
            definition=(
                "Recall@5 against curated, verified historical "
                "incident relevance labels."
            ),
            status="not_evaluable",
            reason=(
                "The historical retrieval fixture is synthetic and "
                "cannot establish production retrieval quality."
            ),
        ),
        "approved_research_recall_at_5": metric(
            None,
            definition="Recall@5 for approved research documents.",
            status="not_evaluable",
            reason=(
                "The approved research corpus inventory is empty "
                f"({len(research_data['documents'])} documents)."
            ),
        ),
        "llm_live_grounded_answer_quality": metric(
            None,
            definition=(
                "Grounded answer quality on curated, human-verified "
                "model responses."
            ),
            status="not_evaluable",
            reason=(
                "No live Groq responses or human-verified answers were "
                "supplied; offline evaluation never calls Groq."
            ),
        ),
        "llm_latency_ms": metric(
            None,
            definition="End-to-end live LLM response latency.",
            status="not_evaluable",
            reason="No live provider requests were made.",
        ),
        "llm_token_usage": metric(
            None,
            definition="Provider-reported prompt and completion token usage.",
            status="not_evaluable",
            reason="No live provider responses were made.",
        ),
        "market_event_precision": metric(
            None,
            definition=(
                "Share of alerts matching a verified market event "
                "within a declared horizon."
            ),
            status="not_evaluable",
            reason=(
                "Synthetic data has no verified market-event labels "
                "or matching horizon."
            ),
        ),
        "market_event_recall": metric(
            None,
            definition="Share of verified market events detected by the system.",
            status="not_evaluable",
            reason=(
                "Synthetic data has no verified market-event labels "
                "or matching horizon."
            ),
        ),
    }
    report = build_report(
        evaluation_name="pulserisk-comprehensive-offline",
        datasets=descriptor,
        configuration={
            "execution_mode": "offline_deterministic",
            "groq_live_evaluation": False,
            "ollama_live_evaluation": False,
            "threshold_production": 0.99,
            "calibration_thresholds": [0.95, 0.975, 0.99, 0.995],
            "detection_replay": {
                "detector": "OnlineIsolationForest",
                "num_trees": 100,
                "num_trees": 100,
                "max_leaf_samples": 32,
                "window_size": 2048,
                "warmup_samples": 60,
                "random_state": 42,
                "gap_policy": (
                    "reset per-symbol detector and calibrator; "
                    "never interpolate"
                ),
                "regime_thresholds": detection_data["regime_definition"],
            },
        },
        sample_counts={
            "synthetic_detection_observations": replay["sample_counts"]["observations"],
            "synthetic_calibration_scores": calibration_data["sample_count"],
            "synthetic_incident_alerts": incidents["alert_count"],
            "synthetic_historical_retrieval_cases": historical["case_count"],
            "deterministic_llm_safety_cases": llm["case_count"],
            "approved_research_documents": len(research_data["documents"]),
        },
        metrics=metrics,
        model_metadata={
            "detector": "pysad.models.OnlineIsolationForest",
            "detector_package": "pysad",
            "detector_version": package_version("pysad"),
            "detector_config": {
                "num_trees": 100,
                "max_leaf_samples": 32,
                "window_size": 2048,
                "warmup_samples": 60,
                "random_state": 42,
            },
            "calibrator": (
                "pysad.transform.probability_calibration."
                "ConformalProbabilityCalibrator"
            ),
            "calibrator_package": "pysad",
            "calibrator_version": package_version("pysad"),
            "calibrator_config": {
                "window_size": 1000,
                "minimum_calibration_samples": 200,
                "alert_threshold": 0.99,
            },
            "embedding_model": os.getenv(
                "PULSERISK_EMBEDDING_MODEL", "nomic-embed-text"
            ),
            "embedding_provider_invoked": False,
            "llm_model": None,
            "llm_provider_invoked": False,
        },
        feature_version="synthetic-v1",
        missing_data=[
            {
                "corpus": "approved_research",
                "reason": "No approved research documents are present.",
            },
            {
                "corpus": "historical_market_labels",
                "reason": "No manually verified event labels and matching horizon.",
            },
            {
                "corpus": "live_llm_evaluation",
                "reason": "Live Groq is opt-in and was not called.",
            },
            {
                "corpus": "project_code_rag",
                "reason": "Requires a populated database index and local Ollama.",
            },
        ],
        limitations=[
            (
                "Synthetic replay output is a pipeline diagnostic, "
                "not production model performance."
            ),
            (
                "Conformal calibrated scores are not probabilities "
                "of future market events."
            ),
            (
                "Synthetic retrieval fixture ranks metric calculations only; "
                "it is not an output from PulseRisk retrieval."
            ),
            (
                "Static prompt-injection detection is a small deterministic "
                "pattern check, not a complete defence."
            ),
            (
                "Secret scanning covers tracked files and common token patterns; "
                "it does not scan Git history or every secret format."
            ),
            *replay["limitations"],
            incidents.get("warning", ""),
        ],
        warnings=[
            "No live provider availability, latency, token usage or cost was measured.",
            "Pricing was not configured; token cost is not evaluated.",
        ],
        commit_sha=git_commit_sha(ROOT),
    )
    report["diagnostics"] = {
        "detection_replay": replay,
        "calibration_sensitivity": calibration,
        "synthetic_incident_grouping": incidents,
        "synthetic_historical_retrieval_fixture": historical,
        "deterministic_llm_cases": llm,
        "security_findings": security_findings,
        "dataset_paths": [
            detection_path.relative_to(ROOT).as_posix(),
            calibration_path.relative_to(ROOT).as_posix(),
            incident_path.relative_to(ROOT).as_posix(),
            history_path.relative_to(ROOT).as_posix(),
            research_path.relative_to(ROOT).as_posix(),
            llm_path.relative_to(ROOT).as_posix(),
        ],
    }
    output = args.output or (
        ROOT / "evals" / "reports" /
        f"pulserisk-evaluation-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    )
    output = output if output.is_absolute() else ROOT / output
    result_path = write_report_atomic(report, output)
    print(json.dumps({
        "report": result_path.as_posix(),
        "schema_version": report["schema_version"],
        "metrics": {
            name: {"value": item["value"], "status": item["status"]}
            for name, item in report["metrics"].items()
        },
    }, indent=2))


if __name__ == "__main__":
    main()
