from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from org_intel.api.app import app, get_checks
from org_intel.stores.health import CheckResult


class FakeCheck:
    def __init__(self, name: str, ok: bool) -> None:
        self.name = name
        self._ok = ok

    def check(self) -> CheckResult:
        return CheckResult(ok=self._ok, detail="fine" if self._ok else "connection refused")


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield TestClient(app)
    app.dependency_overrides.clear()


def _use(*checks: FakeCheck) -> None:
    app.dependency_overrides[get_checks] = lambda: list(checks)


def test_all_ok_returns_200(client: TestClient) -> None:
    _use(FakeCheck("milvus", True), FakeCheck("postgres", True), FakeCheck("neo4j", True))

    r = client.get("/health")

    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert set(r.json()["checks"]) == {"milvus", "postgres", "neo4j"}


def test_one_down_returns_503_with_reason(client: TestClient) -> None:
    _use(FakeCheck("milvus", True), FakeCheck("postgres", True), FakeCheck("neo4j", False))

    r = client.get("/health")

    assert r.status_code == 503
    assert r.json()["status"] == "degraded"
    assert r.json()["checks"]["neo4j"] == {"ok": False, "detail": "connection refused"}
