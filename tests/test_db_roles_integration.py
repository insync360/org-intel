"""M8: the app's Postgres login is not the admin account (needs ./dev.ps1 up and ./dev.ps1 db-setup).

The RLS tests in test_postgres_integration.py now also run through this app account.
"""

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from org_intel.config.settings import PostgresAdminSettings, get_settings
from org_intel.stores.db_setup import setup_roles
from org_intel.stores.postgres_store import postgres_conninfo

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def app_conn():
    try:
        conn = psycopg.connect(postgres_conninfo(get_settings()), autocommit=True)
    except psycopg.OperationalError as exc:
        pytest.skip(f"app role can't log in yet: run ./dev.ps1 db-setup ({type(exc).__name__})")
    yield conn
    conn.close()


def test_setup_is_safe_to_run_twice(app_conn) -> None:
    admin, s = PostgresAdminSettings(), get_settings()
    conninfo = make_conninfo(host=admin.postgres_host, port=admin.postgres_port, dbname=admin.postgres_db,
                             user=admin.postgres_user, password=admin.postgres_password.get_secret_value())
    for _ in range(2):
        done = setup_roles(conninfo, s.postgres_app_user, s.postgres_app_password.get_secret_value(),
                           s.postgres_reader_role, s.postgres_schema)
        assert any("updated" in line for line in done)
        assert not any(s.postgres_app_password.get_secret_value() in line for line in done)  # never echoed


def test_app_logs_in_as_a_role_without_admin_powers(app_conn) -> None:
    s = get_settings()
    row = app_conn.execute("SELECT current_user, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb "
                           "FROM pg_roles WHERE rolname = current_user").fetchone()
    assert row == (s.postgres_app_user, False, False, False, False)


def test_app_role_may_switch_to_the_reader_but_not_to_the_admin(app_conn) -> None:
    s, admin = get_settings(), PostgresAdminSettings()
    with app_conn.transaction():
        app_conn.execute(f'SET LOCAL ROLE "{s.postgres_reader_role}"')
        assert app_conn.execute("SELECT current_user").fetchone()[0] == s.postgres_reader_role
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_conn.execute(f'SET ROLE "{admin.postgres_user}"')


def test_app_role_cannot_create_roles(app_conn) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_conn.execute("CREATE ROLE m8_should_not_exist")


def test_app_owns_the_fact_schema(app_conn) -> None:
    s = get_settings()
    owner = app_conn.execute("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = %s",
                             (s.postgres_schema,)).fetchone()
    if owner is None:
        pytest.skip("no fact schema yet: run ./dev.ps1 ingest")
    assert owner[0] == s.postgres_app_user
