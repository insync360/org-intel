"""POST /ask with a fake pipeline: API key check, request validation, JSON shape."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from org_intel.api.app import app, get_pipeline
from org_intel.config.settings import Settings, get_settings
from org_intel.query.pipeline import Answer, Citation
from org_intel.query.retriever import UnknownAccessLevelError

KEY = "test-key-123"


class FakePipeline:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []

    def ask(self, question: str, access_level: str | None = None) -> Answer:
        self.calls.append((question, access_level))
        if access_level == "top-secret":
            raise UnknownAccessLevelError("Unknown access level 'top-secret'")
        cite = Citation(1, "SPEC-HX-4421_RevB.pdf", "SPEC-HX-4421", "B", 1, "Spec", "Torque for tie-bolts 52 Nm")
        return Answer(question, True, "52 Nm [1]", [cite], debug={"top_rerank_score": -1.2})


def _settings(api_key: str | None) -> Settings:
    return Settings(
        _env_file=None, postgres_password="x", neo4j_password="x",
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
    assert pipeline.calls == [("Torque for HX-4421?", None)]


def test_access_level_is_passed_on(client: TestClient, pipeline: FakePipeline) -> None:
    client.post("/ask", json={"question": "Contracts?", "access_level": "confidential"}, headers={"X-API-Key": KEY})
    assert pipeline.calls == [("Contracts?", "confidential")]


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
def test_missing_or_wrong_key_is_401(client: TestClient, pipeline: FakePipeline, headers: dict) -> None:
    assert client.post("/ask", json={"question": "Torque?"}, headers=headers).status_code == 401
    assert pipeline.calls == []


def test_no_key_configured_disables_ask(client: TestClient, pipeline: FakePipeline) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(None)
    assert client.post("/ask", json={"question": "Torque?"}, headers={"X-API-Key": ""}).status_code == 503


def test_unknown_access_level_is_422(client: TestClient, pipeline: FakePipeline) -> None:
    r = client.post("/ask", json={"question": "Torque?", "access_level": "top-secret"}, headers={"X-API-Key": KEY})
    assert r.status_code == 422


def test_empty_question_is_422(client: TestClient, pipeline: FakePipeline) -> None:
    assert client.post("/ask", json={"question": ""}, headers={"X-API-Key": KEY}).status_code == 422
