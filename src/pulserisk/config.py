import os
import ssl
from collections.abc import Mapping
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL

PROJECT_ROOT = Path(__file__).resolve().parents[2]

load_dotenv(PROJECT_ROOT / ".env")


def get_secret_value(
    name: str,
    environ: Mapping[str, str] | None = None,
) -> str | None:
    """Read a secret from NAME_FILE first, then NAME; never log its value."""
    values = os.environ if environ is None else environ
    secret_file = values.get(f"{name}_FILE")
    if secret_file:
        try:
            value = Path(secret_file).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            return None
        return value or None
    value = values.get(name)
    return value.strip() if value and value.strip() else None


def _required_env(name: str) -> str:
    """Return a required environment variable."""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Required environment variable '{name}' is missing.")
    return value


def get_database_ssl_config() -> ssl.SSLContext | bool | None:
    """Build the asyncpg TLS setting for local or managed PostgreSQL."""
    mode = os.getenv("POSTGRES_SSL_MODE", "disable").strip().lower()
    if mode == "disable":
        return None
    if mode == "require":
        return True
    if mode in {"verify-ca", "verify-full"}:
        ca_file = os.getenv("POSTGRES_SSL_CA_FILE")
        context = ssl.create_default_context(cafile=ca_file or None)
        if mode == "verify-ca":
            context.check_hostname = False
        return context
    raise RuntimeError(
        "POSTGRES_SSL_MODE must be disable, require, verify-ca, or verify-full."
    )


def get_database_url_for_psycopg() -> URL:
    """Return a psycopg URL, including TLS settings where configured."""
    url = get_database_url().set(drivername="postgresql")
    mode = os.getenv("POSTGRES_SSL_MODE", "disable").strip().lower()
    if mode != "disable":
        query = {"sslmode": mode}
        ca_file = os.getenv("POSTGRES_SSL_CA_FILE")
        if ca_file:
            query["sslrootcert"] = ca_file
        url = url.update_query_dict(query)
    return url


def get_database_url() -> URL:
    """Construct the asynchronous PostgreSQL connection URL."""

    database = _required_env("POSTGRES_DB")
    username = _required_env("POSTGRES_USER")
    password = get_secret_value("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError(
            "POSTGRES_PASSWORD or POSTGRES_PASSWORD_FILE must contain "
            "a database password."
        )

    try:
        port = int(os.getenv("POSTGRES_PORT", "5432"))
    except ValueError as exc:
        raise RuntimeError("POSTGRES_PORT must be an integer.") from exc

    if not 1 <= port <= 65535:
        raise RuntimeError("POSTGRES_PORT must be between 1 and 65535.")

    host = os.getenv("POSTGRES_HOST", "127.0.0.1")

    return URL.create(
        drivername="postgresql+asyncpg",
        username=username,
        password=password,
        host=host,
        port=port,
        database=database,
    )
