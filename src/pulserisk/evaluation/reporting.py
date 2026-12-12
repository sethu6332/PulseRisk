"""Versioned, atomic and provenance-aware evaluation reports."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
from importlib.metadata import PackageNotFoundError, version
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPORT_SCHEMA_VERSION = "1.0"


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def describe_dataset(
    *,
    dataset_id: str,
    version: str,
    path: Path,
    data_origin: str,
) -> dict[str, str]:
    content = path.read_bytes()
    return {
        "dataset_id": dataset_id,
        "version": version,
        "path": path.as_posix(),
        "sha256": sha256_bytes(content),
        "data_origin": data_origin,
    }


def git_commit_sha(project_root: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=project_root,
            capture_output=True,
            check=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    value = result.stdout.strip()
    return value if len(value) == 40 else None


def metric(
    value: Any,
    *,
    definition: str,
    status: str = "passed",
    reason: str | None = None,
    sample_count: int | None = None,
) -> dict[str, Any]:
    if status not in {"passed", "failed", "skipped", "not_evaluable"}:
        raise ValueError("Invalid metric status.")
    if status == "not_evaluable" and value is not None:
        raise ValueError("A not-evaluable metric must have a null value.")
    if status != "not_evaluable" and value is None:
        raise ValueError("Use not_evaluable for metrics without a value.")
    return {
        "value": value,
        "definition": definition,
        "status": status,
        "reason": reason,
        "sample_count": sample_count,
    }


def build_report(
    *,
    evaluation_name: str,
    datasets: list[dict[str, str]],
    configuration: dict[str, Any],
    sample_counts: dict[str, int],
    metrics: dict[str, dict[str, Any]],
    model_metadata: dict[str, Any] | None = None,
    feature_version: str | None = None,
    statuses: dict[str, int] | None = None,
    missing_data: list[dict[str, Any]] | None = None,
    limitations: list[str] | None = None,
    errors: list[str] | None = None,
    warnings: list[str] | None = None,
    commit_sha: str | None = None,
) -> dict[str, Any]:
    status_counts = {"passed": 0, "failed": 0, "skipped": 0, "not_evaluable": 0}
    for item in metrics.values():
        status_counts[item["status"]] += 1
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "evaluation_run_id": str(uuid.uuid4()),
        "evaluation_name": evaluation_name,
        "generated_at": datetime.now(UTC).isoformat(),
        "git_commit_sha": commit_sha,
        "datasets": datasets,
        "configuration": configuration,
        "model": model_metadata or {},
        "feature_version": feature_version,
        "sample_counts": sample_counts,
        "metrics": metrics,
        "statuses": statuses or status_counts,
        "missing_data": missing_data or [],
        "known_limitations": limitations or [],
        "errors": errors or [],
        "warnings": warnings or [],
        "runtime": {"python": platform.python_version()},
    }


def write_report_atomic(report: dict[str, Any], output_path: Path) -> Path:
    """Write JSON through a same-directory temporary file and atomic replace."""
    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{output_path.name}.",
        suffix=".tmp",
        dir=output_path.parent,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, output_path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise
    return output_path


def package_version(distribution: str) -> str | None:
    """Return the installed distribution version, or null when unavailable."""
    try:
        return version(distribution)
    except PackageNotFoundError:
        return None
