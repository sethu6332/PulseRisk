"""Security policy helpers and static secret-indicator scanning."""

from __future__ import annotations

import hmac
import re
from collections.abc import Mapping
from pathlib import Path

FRONTEND_SECRET_ENV_PATTERN = re.compile(
    r"\bVITE_[A-Z0-9_]*(?:API_KEY|CLIENT_SECRET|SECRET|TOKEN|PASSWORD)\b"
)
SECRET_PATTERNS = {
    "groq_api_key": re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b"),
    "github_token": re.compile(r"\b(?:ghp|github_pat)_[A-Za-z0-9_]{20,}\b"),
    "openai_api_key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
}
APPROVED_MARKET_TOOLS = {
    "get_incidents",
    "get_incident_detail",
    "compare_incidents",
    "get_market_analytics",
    "get_alerts",
}
ADMIN_PATHS = {"/api/system/start", "/api/system/stop"}


def _read_secret(environ: Mapping[str, str], name: str) -> str:
    value = environ.get(name, "").strip()
    if value:
        return value
    secret_file = environ.get(f"{name}_FILE")
    if not secret_file:
        return ""
    try:
        return Path(secret_file).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""


def validate_production_auth_config(environ: Mapping[str, str]) -> None:
    mode = environ.get("PULSERISK_ENV", "development").strip().lower()
    if mode != "production":
        return
    if environ.get("PULSERISK_AUTH_MODE") != "trusted_proxy":
        raise RuntimeError(
            "Production requires PULSERISK_AUTH_MODE=trusted_proxy; "
            "assistant session cookies are not user authentication."
        )
    if not _read_secret(environ, "PULSERISK_TRUSTED_PROXY_SECRET"):
        raise RuntimeError(
            "Production requires PULSERISK_TRUSTED_PROXY_SECRET or "
            "PULSERISK_TRUSTED_PROXY_SECRET_FILE."
        )


def authenticate_trusted_proxy(
    headers: Mapping[str, str],
    environ: Mapping[str, str],
) -> tuple[str | None, str | None]:
    if environ.get("PULSERISK_ENV", "development").strip().lower() != "production":
        return "development", "admin"
    expected = _read_secret(environ, "PULSERISK_TRUSTED_PROXY_SECRET")
    supplied = headers.get("x-pulserisk-proxy-token", "")
    principal = headers.get("x-pulserisk-user", "").strip()
    role = headers.get("x-pulserisk-role", "user").strip().lower()
    if not expected or not principal or not hmac.compare_digest(supplied, expected):
        return None, None
    return principal, role


def is_admin_path(path: str) -> bool:
    return path in ADMIN_PATHS


def approved_tool_name(name: str) -> bool:
    return name in APPROVED_MARKET_TOOLS


def secret_indicators(content: str, *, path: str = "") -> list[str]:
    lowered = path.lower()
    if lowered == ".env.example" or lowered.endswith("/.env.example"):
        return []
    findings = [
        name for name, pattern in SECRET_PATTERNS.items()
        if pattern.search(content)
    ]
    if FRONTEND_SECRET_ENV_PATTERN.search(content):
        findings.append("frontend_exposed_secret_environment_variable")
    return findings


def scan_tracked_files(paths: list[Path], root: Path) -> list[dict[str, str]]:
    """Scan caller-supplied tracked files without returning secret values."""
    findings = []
    for path in paths:
        relative = path.relative_to(root).as_posix()
        if path.name == ".env" or (
            path.name.startswith(".env.") and path.name != ".env.example"
        ):
            findings.append({"path": relative, "kind": "tracked_env_file"})
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        for kind in secret_indicators(content, path=relative):
            findings.append({"path": relative, "kind": kind})
    return findings
