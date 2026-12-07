"""M12: in-app login. Who may sign in, what each role sees, sessions, lockout, and managing people (no databases)."""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from conftest import PASSWORD, ROOT
from org_intel.accounts.passwords import hash_password, verify_password
from org_intel.accounts.service import Accounts, FirstUser, LoginLimiter, LoginRefused
from org_intel.accounts.stores import MemoryAccountStore
from org_intel.api.app import app, get_document_store, get_pipeline
from org_intel.config.client_config import load_client_config
from org_intel.config.settings import Settings, get_settings
from org_intel.query.pipeline import Answer

CONFIG = load_client_config(ROOT / "config" / "client.yaml")
COOKIE = CONFIG.accounts.cookie_name


class FakePipeline:
    def __init__(self) -> None:
        self.levels: list[str | None] = []

    def ask(self, question, access_level=None, history=None, trace=None, suggest=False) -> Answer:
        self.levels.append(access_level)
        return Answer(question, True, "ok [1]", [])

    def levels_for(self, level):
        return level, [level]


class FakeDocs:
    DOCS = [{"source": "SOP.pdf", "access_level": "internal"}, {"source": "CTR.pdf", "access_level": "confidential"}]

    def list_documents(self, access_levels, department=None, doc_type=None, latest=None):
        return [d | {"doc_no": d["source"][:-4], "title": "", "department": "", "doc_type": "sop", "version": "1",
                     "date": None, "is_latest": True} for d in self.DOCS if d["access_level"] in access_levels]

    def fact_totals(self, access_levels):
        return {}


@pytest.fixture
def pipeline() -> Iterator[FakePipeline]:
    fake = FakePipeline()
    app.dependency_overrides[get_pipeline] = lambda: fake
    app.dependency_overrides[get_document_store] = lambda: FakeDocs()
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, postgres_app_password="x",
                                                               neo4j_password="x", api_key=SecretStr("k"))
    yield fake
    for dep in (get_pipeline, get_document_store, get_settings):
        app.dependency_overrides.pop(dep, None)


@pytest.fixture
def client(pipeline) -> TestClient:
    return TestClient(app)


def sign_in(client: TestClient, username: str, password: str = PASSWORD):
    return client.post("/auth/login", json={"username": username, "password": password})


# --- signing in and out ---------------------------------------------------------------------------------

def test_sign_in_sets_an_httponly_cookie_and_says_who_you_are(client: TestClient) -> None:
    r = sign_in(client, "Quality")  # usernames ignore case
    assert r.status_code == 200
    assert r.json()["role"] == "Quality engineer" and r.json()["access_level"] == "internal"
    assert r.json()["admin"] is False
    header = r.headers["set-cookie"].lower()
    assert "httponly" in header and "samesite=lax" in header
    assert client.get("/auth/me").json()["username"] == "quality"


@pytest.mark.parametrize("username,password", [("quality", "wrong-password"), ("nobody", PASSWORD)])
def test_wrong_username_or_password_get_the_same_answer(client: TestClient, username: str, password: str) -> None:
    r = sign_in(client, username, password)
    assert r.status_code == 401
    assert r.json()["detail"] == "Wrong username or password."
    assert COOKIE not in r.cookies


def test_too_many_wrong_passwords_lock_that_username(client: TestClient) -> None:
    for _ in range(CONFIG.accounts.max_failed_logins):
        sign_in(client, "buyer", "wrong-password")
    r = sign_in(client, "buyer")  # even the right password now waits
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


def test_signing_out_ends_the_session_on_the_server(client: TestClient) -> None:
    sign_in(client, "buyer")
    token = client.cookies.get(COOKIE)
    client.post("/auth/logout")
    client.cookies.set(COOKIE, token)  # a copy of the old cookie no longer works
    assert client.get("/auth/me").status_code == 401


def test_without_signing_in_everything_but_login_is_refused(client: TestClient) -> None:
    assert client.get("/auth/me").status_code == 401
    assert client.get("/documents").status_code == 401
    assert client.post("/ask", json={"question": "Torque?"}).status_code == 401


def test_a_session_expires(memory_accounts: Accounts) -> None:
    now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    accounts = Accounts(memory_accounts._store, CONFIG.accounts, CONFIG.ui.roles, clock=lambda: now[0])
    token, _ = accounts.login("quality", PASSWORD, "1.2.3.4")
    assert accounts.user_for(token) is not None
    now[0] += timedelta(days=CONFIG.accounts.session_days, seconds=1)
    assert accounts.user_for(token) is None


def test_lockout_ends_after_the_wait() -> None:
    clock = [0.0]
    limiter = LoginLimiter(2, 60, clock=lambda: clock[0])
    limiter.failed(["user:a"])
    limiter.failed(["user:a"])
    assert limiter.wait_s(["user:a"]) > 0
    clock[0] = 61
    assert limiter.wait_s(["user:a"]) == 0


# --- the role decides what you see --------------------------------------------------------------------------

def test_the_page_cannot_raise_a_users_level(client: TestClient, pipeline: FakePipeline) -> None:
    sign_in(client, "quality")
    client.post("/ask", json={"question": "Contract terms?", "access_level": "confidential"})
    assert pipeline.levels == ["internal"]
    docs = client.get("/documents?access_level=confidential").json()["documents"]
    assert [d["source"] for d in docs] == ["SOP.pdf"]


def test_an_admin_may_view_as_a_lower_level(client: TestClient, pipeline: FakePipeline) -> None:
    sign_in(client, "boss")
    client.post("/ask", json={"question": "Contract terms?"})
    client.post("/ask", json={"question": "Contract terms?", "access_level": "internal"})
    assert pipeline.levels == ["confidential", "internal"]
    assert client.get("/auth/me").json()["view_levels"] == ["public", "internal", "confidential"]


def test_only_admins_upload(client: TestClient) -> None:
    sign_in(client, "buyer")
    r = client.post("/documents", files={"file": ("SOP-QA-099.pdf", b"%PDF-1.4", "application/pdf")})
    assert r.status_code == 403


def test_the_api_key_still_works_for_scripts(client: TestClient, pipeline: FakePipeline) -> None:
    assert client.post("/ask", json={"question": "Torque?"}, headers={"X-API-Key": "k"}).status_code == 200
    assert pipeline.levels == ["confidential"]


# --- managing people -------------------------------------------------------------------------------------------

def test_admin_adds_a_person_who_can_then_sign_in(client: TestClient) -> None:
    sign_in(client, "boss")
    r = client.post("/admin/users", json={"username": "ana", "display_name": "Ana", "role": "Quality engineer",
                                          "password": "a-long-password"})
    assert r.status_code == 201 and "password" not in r.text
    assert client.post("/admin/users", json={"username": "ANA", "role": "Quality engineer",
                                             "password": "a-long-password"}).status_code == 409
    other = TestClient(app)
    assert sign_in(other, "ana", "a-long-password").json()["role"] == "Quality engineer"


@pytest.mark.parametrize("body,status", [
    ({"username": "x1", "role": "Wizard", "password": "a-long-password"}, 422),
    ({"username": "x1", "role": "Quality engineer", "password": "short"}, 422),
    ({"username": "bad name!", "role": "Quality engineer", "password": "a-long-password"}, 422),
])
def test_bad_new_users_are_refused(client: TestClient, body: dict, status: int) -> None:
    sign_in(client, "boss")
    assert client.post("/admin/users", json=body).status_code == status


def test_only_admins_manage_people(client: TestClient) -> None:
    sign_in(client, "buyer")
    assert client.get("/admin/users").status_code == 403


def test_disabling_someone_signs_them_out(client: TestClient) -> None:
    them = TestClient(app)
    sign_in(them, "buyer")
    sign_in(client, "boss")
    buyer = next(u for u in client.get("/admin/users").json()["users"] if u["username"] == "buyer")
    assert client.patch(f"/admin/users/{buyer['id']}", json={"disabled": True}).json()["disabled"] is True
    assert them.get("/auth/me").status_code == 401
    assert sign_in(them, "buyer").status_code == 401


def test_an_admin_cannot_lock_themselves_out(client: TestClient) -> None:
    me = sign_in(client, "boss")
    boss = next(u for u in client.get("/admin/users").json()["users"] if u["username"] == "boss")
    assert me.status_code == 200
    assert client.patch(f"/admin/users/{boss['id']}", json={"disabled": True}).status_code == 422
    assert client.patch(f"/admin/users/{boss['id']}", json={"role": "Quality engineer"}).status_code == 422


def test_changing_your_password_ends_every_session(client: TestClient) -> None:
    sign_in(client, "quality")
    assert client.post("/auth/password", json={"current": "nope", "new": "another-password"}).status_code == 422
    assert client.post("/auth/password", json={"current": PASSWORD, "new": "another-password"}).status_code == 200
    assert client.get("/auth/me").status_code == 401
    assert sign_in(client, "quality", "another-password").status_code == 200


# --- the first users ---------------------------------------------------------------------------------------------

def test_first_start_makes_users_from_the_caddy_hashes() -> None:
    accounts = Accounts(MemoryAccountStore(), CONFIG.accounts, CONFIG.ui.roles)
    made = accounts.seed([FirstUser("owner", hash_password("owner-password"), "Administrator"),
                          FirstUser("tester", "paste-hash-here", "Quality engineer")])  # not a hash: skipped
    assert made == ["owner"]
    assert accounts.login("owner", "owner-password", "1.1.1.1")[1].role == "Administrator"
    assert accounts.seed([FirstUser("x", hash_password("x-password-1"), "Administrator")]) == []  # not empty now


def test_a_login_with_a_role_no_longer_in_config_is_refused() -> None:
    store = MemoryAccountStore()
    store.add_user("old", "Old", hash_password("old-password"), "Retired role")
    with pytest.raises(LoginRefused):
        Accounts(store, CONFIG.accounts, CONFIG.ui.roles).login("old", "old-password", "1.1.1.1")


def test_passwords_are_bcrypt_and_broken_hashes_are_a_plain_no() -> None:
    hashed = hash_password("secret-password")
    assert hashed.startswith("$2b$") and verify_password("secret-password", hashed)
    assert not verify_password("secret-password", "not-a-hash")
    assert not verify_password("x" * 100, hashed)  # over bcrypt's 72 bytes


def test_classic_check_lets_only_administrators_through() -> None:
    """/classic (Streamlit) calls the API with the server's key and offers every level: other roles stay out."""
    from fastapi.testclient import TestClient

    from org_intel.api.app import app

    def signed_in(name: str) -> TestClient:
        c = TestClient(app)
        assert c.post("/auth/login", json={"username": name, "password": PASSWORD}).status_code == 200
        return c

    assert signed_in("boss").get("/auth/check").status_code == 200
    assert signed_in("quality").get("/auth/check").status_code == 403
    assert TestClient(app).get("/auth/check").status_code == 401
