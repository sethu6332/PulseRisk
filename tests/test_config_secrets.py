from pulserisk.config import get_database_url, get_secret_value


def test_get_secret_value_prefers_mounted_secret_file(tmp_path):
    secret_file = tmp_path / "database-password"
    secret_file.write_text("mounted-password", encoding="utf-8")

    value = get_secret_value(
        "POSTGRES_PASSWORD",
        {
            "POSTGRES_PASSWORD": "environment-password",
            "POSTGRES_PASSWORD_FILE": str(secret_file),
        },
    )

    assert value == "mounted-password"


def test_get_secret_value_fails_closed_for_missing_or_empty_file(tmp_path):
    missing = tmp_path / "missing-secret"
    assert get_secret_value("GROQ_API_KEY", {"GROQ_API_KEY_FILE": str(missing)}) is None

    empty = tmp_path / "empty-secret"
    empty.write_text("", encoding="utf-8")
    assert get_secret_value("GROQ_API_KEY", {"GROQ_API_KEY_FILE": str(empty)}) is None


def test_database_url_uses_password_mounted_from_secret_file(monkeypatch, tmp_path):
    secret_file = tmp_path / "database-password"
    secret_file.write_text("production-test-password", encoding="utf-8")
    monkeypatch.setenv("POSTGRES_DB", "pulserisk")
    monkeypatch.setenv("POSTGRES_USER", "pulserisk_app")
    monkeypatch.setenv("POSTGRES_PASSWORD_FILE", str(secret_file))
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    monkeypatch.setenv("POSTGRES_HOST", "database.internal")
    monkeypatch.setenv("POSTGRES_PORT", "5432")

    url = get_database_url()

    assert url.password == "production-test-password"
    assert url.host == "database.internal"
