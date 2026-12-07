"""M12: users, sessions and chats in real Postgres (needs ./dev.ps1 up and db-setup).
The reader role, which runs AI-written SQL, must not be able to read any of it."""

import secrets
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from psycopg import sql

from org_intel.accounts.stores import PostgresAccountStore
from org_intel.chats.store import PostgresChatStore
from org_intel.config.settings import get_settings
from org_intel.stores.postgres_store import postgres_conninfo

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def conninfo() -> str:
    info = postgres_conninfo(get_settings())
    try:
        psycopg.connect(info).close()
    except psycopg.OperationalError as exc:
        pytest.skip(f"app role can't log in yet: run ./dev.ps1 db-setup ({type(exc).__name__})")
    return info


@pytest.fixture
def two_users(conninfo):
    accounts = PostgresAccountStore(conninfo)
    accounts.ensure_schema()
    tag = secrets.token_hex(4)
    a = accounts.add_user(f"it-a-{tag}", "A", "$2b$12$x", "Quality engineer")
    b = accounts.add_user(f"it-b-{tag}", "B", "$2b$12$x", "Quality engineer")
    yield accounts, a, b
    with psycopg.connect(conninfo, autocommit=True) as conn:
        conn.execute("DELETE FROM app.users WHERE id = ANY(%s)", ([a.id, b.id],))


def test_sessions_expire_and_end(two_users) -> None:
    accounts, a, _ = two_users
    now = datetime.now(timezone.utc)
    accounts.create_session("h-live-" + a.username, a.id, now + timedelta(days=1))
    accounts.create_session("h-old-" + a.username, a.id, now - timedelta(seconds=1))
    assert accounts.session_user("h-live-" + a.username, now).id == a.id
    assert accounts.session_user("h-old-" + a.username, now) is None
    accounts.delete_session("h-live-" + a.username)
    assert accounts.session_user("h-live-" + a.username, now) is None


def test_chats_belong_to_their_owner(conninfo, two_users) -> None:
    _, a, b = two_users
    chats = PostgresChatStore(conninfo)
    chats.ensure_schema()
    chat = chats.create_chat(a.id, "Warranty gaps")
    msg = chats.add_message(chat.id, "q?", {"found": False, "answer": "Not found", "declined_reason": "low_score"},
                            [{"step": "declined"}], "internal")
    assert [m.question for m in chats.messages(chat.id)] == ["q?"]
    assert chats.get_chat(b.id, chat.id) is None
    assert chats.rename_chat(b.id, chat.id, "mine now") is None
    assert chats.delete_chat(b.id, chat.id) is False
    assert chats.set_feedback(b.id, msg.id, -1, "x") is False
    assert chats.set_feedback(a.id, msg.id, -1, "wrong supplier") is True
    assert any(r["question"] == "q?" for r in chats.review("unanswered", 50))
    assert chats.delete_chat(a.id, chat.id) is True


def test_reader_role_cannot_see_the_app_schema(conninfo, two_users) -> None:
    reader = get_settings().postgres_reader_role
    with psycopg.connect(conninfo, autocommit=True) as conn:
        conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(reader)))
        for table in ("users", "sessions", "chats", "messages"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql.SQL("SELECT 1 FROM app.{} LIMIT 1").format(sql.Identifier(table)))
