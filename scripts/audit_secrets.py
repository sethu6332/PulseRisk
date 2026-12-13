"""Fail when tracked files contain local env files or common API-token patterns."""

from __future__ import annotations

import subprocess
from pathlib import Path

from pulserisk.evaluation.security import scan_tracked_files

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"Could not enumerate tracked files: {exc}") from exc

    paths = [
        ROOT / item
        for item in result.stdout.decode("utf-8", errors="replace").split("\0")
        if item and (ROOT / item).is_file()
    ]
    findings = scan_tracked_files(paths, ROOT)
    if findings:
        for finding in findings:
            print(f"{finding['path']}: {finding['kind']}")
        raise SystemExit(1)
    print(f"Security scan passed for {len(paths)} tracked files.")


if __name__ == "__main__":
    main()
