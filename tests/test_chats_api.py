"""M12: saved chats. Each answer is stored in the person's own chat; history comes from the store; nobody else can
see, continue, rename or delete it; a stopped answer is not saved; feedback reaches the admin lists."""

import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from conftest import PASSWORD
from org_intel.api.app import _Saver, _stream, app, get_pipeline
from org_intel.api.auth import Caller
from org_intel.chats.store import MemoryChatStore, title_from
from org_intel.config.client_config import UiRole
from org_intel.config.settings import Settings, get_settings
from org_intel.query.pipeline import Answer
from org_intel.query.rewriter import Turn


class FakePipeline:
    """Answers 'ok' unless the question says 'unknown'; remembers the history it was given."""

    def __init__(self) -> None:
        self.histories: list[list[Turn]] = []

    def levels_for(self, level):
        return level, [level]

    def ask(self, question, access_level=None, history=None, trace=None, suggest=False) -> Answer:
        self.histories.append(list(history or []))
        trace.emit("understood", question=question, access_level=access_level)
        found = "unknown" not in question
        answer = Answer(question, found, f"answer to {question} [1]" if found else "Not found", [],
                        declined_reason=None if found else "low_score")
        trace.emit("answered" if found else "declined", answer=answer.to_dict())
        return answer


@pytest.fixture
def pipeline() -> Iterator[FakePipeline]:
    fake = FakePipeline()
    app.dependency_overrides[get_pipeline] = lambda: fake
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, postgres_app_password="x",
                                                               neo4j_password="x", api_key=SecretStr("k"))
    yield fake
    app.dependency_overrides.pop(get_pipeline, None)
    app.dependency_overrides.pop(get_settings, None)


def person(name: str) -> TestClient:
    c = TestClient(app)
    assert c.post("/auth/login", json={"username": name, "password": PASSWORD}).status_code == 200
    return c


def ask(client: TestClient, question: str, chat_id: str | None = None, **extra) -> list[dict]:
    body = {"question": question, **({"chat_id": chat_id} if chat_id else {}), **extra}
    r = client.post("/ask/stream", json=body)
    assert r.status_code == 200, r.text
    return [json.loads(line[5:]) for line in r.text.splitlines() if line.startswith("data:")]


def test_the_first_answer_creates_a_chat_named_after_the_question(pipeline, memory_chats: MemoryChatStore) -> None:
    quinn = person("quality")
    events = ask(quinn, "What is the torque for HX-4421 tie bolts?")
    saved = events[-1]
    assert saved["step"] == "saved" and saved["new_chat"] is True
    assert saved["chat"]["title"] == "What is the torque for HX-4421 tie bolts?"
    chats = quinn.get("/chats").json()["chats"]
    assert [c["id"] for c in chats] == [saved["chat"]["id"]]
    opened = quinn.get(f"/chats/{saved['chat']['id']}").json()
    assert opened["messages"][0]["answer"]["answer"].startswith("answer to")
    assert [e["step"] for e in opened["messages"][0]["events"]] == ["understood", "answered"]  # the route, kept
    assert opened["messages"][0]["access_level"] == "internal"


def test_a_follow_up_reads_the_history_from_the_saved_chat(pipeline: FakePipeline) -> None:
    quinn = person("quality")
    chat_id = ask(quinn, "Torque for HX-4421?")[-1]["chat"]["id"]
    events = ask(quinn, "And for VB-2207?", chat_id,
                 history=[{"question": "made up by the page", "answer": "ignored"}])
    assert events[-1]["new_chat"] is False and events[-1]["chat"]["id"] == chat_id
    assert pipeline.histories[-1] == [Turn("Torque for HX-4421?", "answer to Torque for HX-4421? [1]")]
    assert len(quinn.get(f"/chats/{chat_id}").json()["messages"]) == 2


def test_nobody_else_can_open_continue_rename_or_delete_a_chat(pipeline: FakePipeline) -> None:
    quinn, bea = person("quality"), person("buyer")
    chat_id = ask(quinn, "Torque for HX-4421?")[-1]["chat"]["id"]
    assert bea.get(f"/chats/{chat_id}").status_code == 404
    assert bea.post("/ask/stream", json={"question": "And VB-2207?", "chat_id": chat_id}).status_code == 404
    assert bea.patch(f"/chats/{chat_id}", json={"title": "mine now"}).status_code == 404
    assert bea.delete(f"/chats/{chat_id}").status_code == 404
    assert bea.get("/chats").json()["chats"] == []
    assert quinn.get(f"/chats/{chat_id}").status_code == 200


def test_rename_and_delete(pipeline: FakePipeline) -> None:
    quinn = person("quality")
    chat_id = ask(quinn, "Torque for HX-4421?")[-1]["chat"]["id"]
    assert quinn.patch(f"/chats/{chat_id}", json={"title": "  Torque   notes "}).json()["title"] == "Torque notes"
    assert quinn.delete(f"/chats/{chat_id}").status_code == 200
    assert quinn.get(f"/chats/{chat_id}").status_code == 404


def test_feedback_reaches_the_admin_lists(pipeline: FakePipeline) -> None:
    quinn, bea, boss = person("quality"), person("buyer"), person("boss")
    message_id = ask(quinn, "Torque for HX-4421?")[-1]["message_id"]
    ask(quinn, "Something unknown?")
    assert bea.post(f"/messages/{message_id}/feedback", json={"value": -1}).status_code == 404  # not hers
    assert quinn.post(f"/messages/{message_id}/feedback", json={"value": -1, "comment": "wrong bolt"}).status_code == 200
    down = boss.get("/admin/feedback?kind=down").json()["items"]
    assert [(i["question"], i["comment"], i["username"]) for i in down] == [("Torque for HX-4421?", "wrong bolt", "quality")]
    unanswered = boss.get("/admin/feedback?kind=unanswered").json()["items"]
    assert [(i["question"], i["declined_reason"]) for i in unanswered] == [("Something unknown?", "low_score")]
    assert quinn.get("/admin/feedback").status_code == 403


def test_scripts_with_the_api_key_get_no_saved_chat(pipeline: FakePipeline, memory_chats: MemoryChatStore) -> None:
    r = TestClient(app).post("/ask/stream", json={"question": "Torque?"}, headers={"X-API-Key": "k"})
    assert '"saved"' not in r.text and memory_chats.chats == {}


def test_a_stopped_answer_is_not_saved(memory_accounts, memory_chats: MemoryChatStore) -> None:
    user = memory_accounts._store.find_user("quality")[0]
    caller = Caller(user, UiRole(label="Quality engineer", access_level="internal"))
    stream = _stream(FakePipeline(), "Torque?", "internal", [], _Saver(memory_chats, caller, None, "Torque?", "internal", 60))
    for chunk in stream:
        if b"answered" in chunk:
            break  # the browser pressed Stop: it reads no further
    stream.close()
    assert memory_chats.chats == {} and memory_chats.saved == []


def test_titles_are_cut_at_a_word() -> None:
    assert title_from("Which supplier contracts have no warranty clause at all?", 30) == "Which supplier contracts have…"
    assert title_from("  short   one ", 30) == "short one"
