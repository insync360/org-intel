import pytest
from pydantic import ValidationError

from org_intel.config.settings import Settings


def _clear(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("POSTGRES_PASSWORD", "NEO4J_PASSWORD", "MILVUS_URI", "POSTGRES_PORT"):
        monkeypatch.delenv(name, raising=False)


def test_loads_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("POSTGRES_PASSWORD", "pg-secret")
    monkeypatch.setenv("NEO4J_PASSWORD", "neo-secret")
    monkeypatch.setenv("POSTGRES_PORT", "6543")

    s = Settings(_env_file=None)  # ignore the real .env in tests

    assert s.postgres_port == 6543
    assert s.postgres_password.get_secret_value() == "pg-secret"
    assert s.milvus_uri == "http://localhost:19530"  # default


def test_missing_password_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_passwords_are_hidden_when_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("POSTGRES_PASSWORD", "pg-secret")
    monkeypatch.setenv("NEO4J_PASSWORD", "neo-secret")

    text = repr(Settings(_env_file=None))

    assert "pg-secret" not in text
    assert "neo-secret" not in text
