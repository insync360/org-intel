"""POST /ask with a fake pipeline: API key check, request validation, JSON shape, conversation history (M8)."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from org_intel.api.app import app, create_app, get_pipeline
from org_intel.config.settings import Settings, get_settings
from org_intel.query.pipeline import Answer, Citation
from org_intel.query.retriever import UnknownAccessLevelError
from org_intel.query.rewriter import Turn

KEY = "test-key-123"


class FakePipeline:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []
        self.histories: list[list[Turn]] = []

    def ask(self, question: str, access_level: str | None = None, history: list[Turn] | None = None) -> Answer:
        self.calls.append((question, access_level))
        self.histories.append(list(history or []))
        if access_level == "top-secret":
            raise UnknownAccessLevelError("Unknown access level 'top-secret'")
        cite = Citation(1, "SPEC-HX-4421_RevB.pdf", "SPEC-HX-4421", "B", 1, "Spec", "Torque for tie-bolts 52 Nm")
        return Answer(question, True, "52 Nm [1]", [cite], debug={"top_rerank_score": -1.2})


def _settings(api_key: str | None) -> Settings:
    return Settings(
        _env_file=None, postgres_app_password="x", neo4j_password="x",
        api_key=SecretStr(api_key) if api_key else None,
    )


@pytest.fixture
def pipeline() -> Iterator[FakePipeline]:
    fake = FakePipeline()
    app.dependency_overrides[get_pipeline] = lambda: fake
    app.dependency_overrides[get_settings] = lambda: _settings(KEY)
    yield fake
    app.dependency_overrides.clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_answer_with_citations(client: TestClient, pipeline: FakePipeline) -> None:
    r = client.post("/ask", json={"question": "Torque for HX-4421?"}, headers={"X-API-Key": KEY})
    assert r.status_code == 200
    body = r.json()
    assert body["found"] is True
    assert body["answer"] == "52 Nm [1]"
    assert body["citations"][0]["source"] == "SPEC-HX-4421_RevB.pdf"
    assert body["citations"][0]["version"] == "B"
    assert pipeline.calls == [("Torque for HX-4421?", "confidential")]  # the API key: the top level


def test_access_level_is_passed_on(client: TestClient, pipeline: FakePipeline) -> None:
    client.post("/ask", json={"question": "Contracts?", "access_level": "confidential"}, headers={"X-API-Key": KEY})
    assert pipeline.calls == [("Contracts?", "confidential")]


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
def test_missing_or_wrong_key_is_401(client: TestClient, pipeline: FakePipeline, headers: dict) -> None:
    assert client.post("/ask", json={"question": "Torque?"}, headers=headers).status_code == 401
    assert pipeline.calls == []


def test_no_key_configured_means_only_signed_in_people(client: TestClient, pipeline: FakePipeline) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(None)
    assert client.post("/ask", json={"question": "Torque?"}, headers={"X-API-Key": ""}).status_code == 401


def test_unknown_access_level_is_422(client: TestClient, pipeline: FakePipeline) -> None:
    r = client.post("/ask", json={"question": "Torque?", "access_level": "top-secret"}, headers={"X-API-Key": KEY})
    assert r.status_code == 422


def test_empty_question_is_422(client: TestClient, pipeline: FakePipeline) -> None:
    assert client.post("/ask", json={"question": ""}, headers={"X-API-Key": KEY}).status_code == 422


# --- M8: conversation history ---------------------------------------------------------------------

def test_history_is_passed_to_the_pipeline(client: TestClient, pipeline: FakePipeline) -> None:
    history = [{"question": "Which supplier contracts expire in 2027?", "answer": "Lakeside Fasteners (2027-01-31) ..."}]
    r = client.post("/ask", json={"question": "When does the Lakeside one end?", "history": history},
                    headers={"X-API-Key": KEY})
    assert r.status_code == 200
    assert pipeline.histories == [[Turn("Which supplier contracts expire in 2027?", "Lakeside Fasteners (2027-01-31) ...")]]
    assert "rewritten_question" in r.json()


def test_no_history_is_a_new_chat(client: TestClient, pipeline: FakePipeline) -> None:
    r = client.post("/ask", json={"question": "Torque for HX-4421?"}, headers={"X-API-Key": KEY})
    assert pipeline.histories == [[]]
    assert r.json()["rewritten_question"] is None


@pytest.mark.parametrize("history", [
    [{"question": "q?", "answer": "a"}] * 21,  # too many turns
    [{"question": "q?", "answer": "x" * 4001}],  # answer too long
    [{"question": "", "answer": "a"}],  # empty question
    [{"question": "q?"}],  # answer missing
])
def test_bad_history_is_422(client: TestClient, pipeline: FakePipeline, history: list) -> None:
    r = client.post("/ask", json={"question": "Torque?", "history": history}, headers={"X-API-Key": KEY})
    assert r.status_code == 422
    assert pipeline.calls == []


# --- M8: every endpoint but /health needs the key -------------------------------------------------

def _all_routes(routes: list) -> list:
    """Routes of the app, including those on included routers (FastAPI keeps those one level down)."""
    found = []
    for route in routes:
        inner = getattr(route, "original_router", None)
        found += _all_routes(inner.routes) if inner is not None else [route]
    return found


OPEN = {"/health", "/auth/login", "/auth/logout", "/auth/info"}  # everything else needs a signed-in person or the key


def test_every_endpoint_except_health_needs_the_key(client: TestClient, pipeline: FakePipeline) -> None:
    """Walks every route the app has, so an endpoint added later without the key fails this test."""
    checked = []
    for route in _all_routes(app.routes):
        methods = getattr(route, "methods", None) or set()
        if route.path in OPEN or not methods:
            continue
        for method in methods - {"HEAD", "OPTIONS"}:
            path = route.path.replace("{", "").replace("}", "")  # /jobs/{id} -> /jobs/id
            r = client.request(method, path)
            assert r.status_code == 401, f"{method} {route.path} answered {r.status_code} without the API key"
            checked.append(f"{method} {route.path}")
    assert "POST /ask" in checked


def test_health_needs_no_key(client: TestClient) -> None:
    from org_intel.api.app import get_checks
    app.dependency_overrides[get_checks] = lambda: []
    try:
        assert client.get("/health").status_code == 200
    finally:
        app.dependency_overrides.pop(get_checks)


def test_swagger_pages_are_off_by_default() -> None:
    off = TestClient(create_app(docs=False))
    assert off.get("/docs").status_code == 404
    assert off.get("/openapi.json").status_code == 404
    assert TestClient(create_app(docs=True)).get("/openapi.json").status_code == 200


# --- M8: POST /ask/stream (live trace) ------------------------------------------------------------

class StreamPipeline:
    """Emits a fixed trace; `crash` makes it fail halfway."""

    def __init__(self, crash: bool = False) -> None:
        self.crash = crash

    def levels_for(self, access_level):
        if access_level == "top-secret":
            raise UnknownAccessLevelError("Unknown access level 'top-secret'")
        return access_level or "internal", ["public", "internal"]

    def ask(self, question, access_level=None, history=None, trace=None, suggest=False):
        trace.emit("understood", question=question, access_level=access_level or "internal")
        trace.emit("routed", route="sql")
        trace.emit("sql_written", sql="SELECT supplier, source AS sources FROM contracts", tables=["contracts"])
        if self.crash:
            raise RuntimeError("database went away")
        answer = Answer(question, True, "Two contracts [1]", route="sql")
        trace.emit("answered", route="sql", answer=answer.to_dict())
        return answer


def _events(body: str) -> list[tuple[str, dict]]:
    import json
    out = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        out.append((fields["event"], json.loads(fields["data"])))
    return out


@pytest.fixture
def stream_app():
    app.dependency_overrides[get_settings] = lambda: _settings(KEY)
    yield
    app.dependency_overrides.clear()


def test_stream_sends_each_step_then_the_answer(client: TestClient, stream_app) -> None:
    app.dependency_overrides[get_pipeline] = lambda: StreamPipeline()
    r = client.post("/ask/stream", json={"question": "Which contracts have no warranty?"}, headers={"X-API-Key": KEY})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = _events(r.text)
    assert [name for name, _ in events] == ["understood", "routed", "sql_written", "answered"]
    assert events[2][1]["sql"].startswith("SELECT") and events[2][1]["tables"] == ["contracts"]
    assert all("elapsed_ms" in data and data["step"] == name for name, data in events)
    assert events[-1][1]["answer"]["answer"] == "Two contracts [1]"  # same JSON as /ask


def test_stream_crash_ends_with_an_error_event(client: TestClient, stream_app) -> None:
    app.dependency_overrides[get_pipeline] = lambda: StreamPipeline(crash=True)
    r = client.post("/ask/stream", json={"question": "Which contracts?"}, headers={"X-API-Key": KEY})
    events = _events(r.text)
    assert [name for name, _ in events][-1] == "error"
    assert "database went away" in events[-1][1]["detail"]


def test_stream_bad_level_is_422_before_streaming(client: TestClient, stream_app) -> None:
    app.dependency_overrides[get_pipeline] = lambda: StreamPipeline()
    r = client.post("/ask/stream", json={"question": "Which contracts?", "access_level": "top-secret"},
                    headers={"X-API-Key": KEY})
    assert r.status_code == 422


def test_stream_needs_the_key(client: TestClient, stream_app) -> None:
    app.dependency_overrides[get_pipeline] = lambda: StreamPipeline()
    assert client.post("/ask/stream", json={"question": "Which contracts?"}).status_code == 401
