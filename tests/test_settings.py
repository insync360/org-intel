import pytest
from pydantic import ValidationError

from org_intel.config.settings import PostgresAdminSettings, Settings


def _clear(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("POSTGRES_PASSWORD", "POSTGRES_APP_PASSWORD", "POSTGRES_APP_USER", "NEO4J_PASSWORD",
                 "MILVUS_URI", "POSTGRES_PORT", "API_DOCS"):
        monkeypatch.delenv(name, raising=False)


def test_loads_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("POSTGRES_APP_PASSWORD", "pg-secret")
    monkeypatch.setenv("NEO4J_PASSWORD", "neo-secret")
    monkeypatch.setenv("POSTGRES_PORT", "6543")

    s = Settings(_env_file=None)  # ignore the real .env in tests

    assert s.postgres_port == 6543
    assert s.postgres_app_user == "kb_app"  # default
    assert s.postgres_app_password.get_secret_value() == "pg-secret"
    assert s.api_docs is False
    assert s.milvus_uri == "http://localhost:19530"  # default


def test_missing_password_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_passwords_are_hidden_when_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("POSTGRES_APP_PASSWORD", "pg-secret")
    monkeypatch.setenv("NEO4J_PASSWORD", "neo-secret")

    text = repr(Settings(_env_file=None))

    assert "pg-secret" not in text
    assert "neo-secret" not in text


def test_app_settings_never_load_the_admin_password(monkeypatch: pytest.MonkeyPatch) -> None:
    """M8: the app logs in as a non-superuser role; the admin password is only for ./dev.ps1 db-setup."""
    _clear(monkeypatch)
    monkeypatch.setenv("POSTGRES_PASSWORD", "admin-secret")
    monkeypatch.setenv("POSTGRES_APP_PASSWORD", "app-secret")
    monkeypatch.setenv("NEO4J_PASSWORD", "neo-secret")

    s = Settings(_env_file=None)

    assert "admin-secret" not in str(s.model_dump())
    assert not hasattr(s, "postgres_password")
    admin = PostgresAdminSettings(_env_file=None)
    assert admin.postgres_user == "orgintel"
    assert admin.postgres_password.get_secret_value() == "admin-secret"


def test_missing_app_password_names_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("POSTGRES_PASSWORD", "admin-secret")  # the admin password is not enough
    monkeypatch.setenv("NEO4J_PASSWORD", "neo-secret")
    with pytest.raises(ValidationError, match="postgres_app_password"):
        Settings(_env_file=None)
