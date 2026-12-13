from pulserisk.evaluation.security import (
    authenticate_trusted_proxy,
    validate_production_auth_config,
)


def test_trusted_proxy_secret_can_be_loaded_from_file(tmp_path):
    secret_file = tmp_path / "proxy-secret"
    secret_file.write_text("test-secret-value", encoding="utf-8")
    environ = {
        "PULSERISK_ENV": "production",
        "PULSERISK_AUTH_MODE": "trusted_proxy",
        "PULSERISK_TRUSTED_PROXY_SECRET_FILE": str(secret_file),
    }
    validate_production_auth_config(environ)
    principal, role = authenticate_trusted_proxy(
        {
            "x-pulserisk-proxy-token": "test-secret-value",
            "x-pulserisk-user": "reviewer",
            "x-pulserisk-role": "user",
        },
        environ,
    )
    assert principal == "reviewer"
    assert role == "user"


def test_missing_or_unreadable_secret_file_fails_closed(tmp_path):
    import pytest
    environ = {
        "PULSERISK_ENV": "production",
        "PULSERISK_AUTH_MODE": "trusted_proxy",
        "PULSERISK_TRUSTED_PROXY_SECRET_FILE": str(tmp_path / "missing"),
    }
    with pytest.raises(RuntimeError, match="TRUSTED_PROXY_SECRET"):
        validate_production_auth_config(environ)
    principal, role = authenticate_trusted_proxy(
        {"x-pulserisk-user": "reviewer"},
        environ,
    )
    assert principal is None
    assert role is None
