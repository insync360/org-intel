"""M8 Part C: GET /eval/runs, /eval/latest, /eval/compare and GET /graph with fakes (no databases)."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from org_intel.api.app import app, get_config, get_document_store
from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.config.settings import Settings, get_settings
from org_intel.evaluation.proof import ResultsFolder, RunName, proof_metrics
from tests.test_graph import COMPONENTS, CONTRACTS, DEFECTS

ROOT = Path(__file__).resolve().parents[1]
KEY = "test-key-123"
H = {"X-API-Key": KEY}


def _row(qid, outcome, answerable=True, found=True, route="search", **extra):
    verdict = outcome if outcome in ("correct", "partial", "wrong") else None
    return {"id": qid, "question": f"question {qid}", "failure_type": "numbers", "answerable": answerable,
            "found": found, "outcome": outcome, "verdict": verdict, "route": route, "recall_at_k": 1.0 if answerable else None,
            "answer": "a", "reason": "", **extra}


def _payload(run, rows, **overall):
    base = {"n": len(rows), "answerable": 3, "correct": 2, "partial": 0, "wrong": 1, "answered": 3,
            "citation_hits": 3, "false_declines": 0, "unanswerable": 1, "correct_declines": 1, "mrr_rerank": 0.9,
            "key_facts": 0.8}
    return {"meta": {"run": run, "routing": "on" if "on" in run else "off", "questions": len(rows), "git_commit": "abc"},
            "summary": {"overall": {**base, **overall},
                        "by_type": {"numbers": {"n": len(rows), "correct": overall.get("correct", 2), "answerable": 3}}},
            "rows": rows}


OLD_OFF = _payload("2026-12-06-router-off", [_row("Q01", "wrong"), _row("Q02", "correct"), _row("Q41", "correct"),
                                             _row("Q36", "correct_decline", answerable=False, found=False)])
NEW_OFF = _payload("2026-12-07-router-off", [_row("Q01", "wrong"), _row("Q02", "correct"), _row("Q41", "correct"),
                                             _row("Q36", "correct_decline", answerable=False, found=False)])
NEW_ON = _payload("2026-12-07-router-on", [
    _row("Q01", "correct", route="sql", precision_at_k=0.6, faithfulness="faithful"),
    _row("Q02", "partial", precision_at_k=0.4, faithfulness="partly"),
    _row("Q41", "correct", precision_at_k=1.0, faithfulness="faithful"),
    _row("Q36", "correct_decline", answerable=False, found=False)], correct=2, wrong=0, latency_p50=3.2, latency_p95=9.9)


@pytest.fixture
def results(tmp_path: Path) -> Path:
    for p in (OLD_OFF, NEW_OFF, NEW_ON):
        (tmp_path / f"{p['meta']['run']}.json").write_text(json.dumps(p), encoding="utf-8")
    (tmp_path / "2026-12-07-router-on.md").write_text("# not json", encoding="utf-8")
    (tmp_path.parent / "secret.json").write_text("{}", encoding="utf-8")
    return tmp_path


class FakeFacts:
    def fact_rows(self, table, access_levels):
        rows = {"defects": DEFECTS, "components": COMPONENTS, "contracts": CONTRACTS}.get(table, [])
        return [] if table == "contracts" and "confidential" not in access_levels else rows


@pytest.fixture
def client(results: Path) -> Iterator[TestClient]:
    config: ClientConfig = load_client_config(ROOT / "config" / "client.yaml")
    config.evaluation.results_dir = results
    settings = Settings(_env_file=None, postgres_app_password="x", neo4j_password="x", api_key=SecretStr(KEY))
    app.dependency_overrides.update({get_settings: lambda: settings, get_config: lambda: config,
                                     get_document_store: FakeFacts})
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_run_names() -> None:
    assert RunName.parse("2026-12-06-router-off-3") == RunName("2026-12-06-router-off-3", "2026-12-06", "router-off", 3)
    assert RunName.parse("2026-12-07-router-on-memory-off").label == "router-on-memory-off"
    assert RunName.parse("2026-12-06").label == "" and RunName.parse("notes") is None


def test_latest_per_label(results: Path) -> None:
    folder = ResultsFolder(results)
    assert folder.latest("router-off") == "2026-12-07-router-off"
    assert folder.latest("router-on") == "2026-12-07-router-on" and folder.latest("nope") is None
    assert folder.load("../secret") is None


def test_proof_metrics_new_and_old_files() -> None:
    m = proof_metrics(NEW_ON)
    assert m["accuracy"] == {"value": 0.667, "part": 2, "whole": 3}
    assert m["not_found_precision"] == {"value": 1.0, "part": 1, "whole": 1}
    assert m["faithfulness"]["part"] == 2 and m["faithfulness"]["whole"] == 3
    assert m["precision_at_k"]["value"] == pytest.approx(0.667, abs=0.001)
    assert m["recall_at_k_search"]["whole"] == 2  # Q01 went to SQL
    assert m["latency_p95_s"]["value"] == 9.9
    old = proof_metrics(OLD_OFF)
    assert old["precision_at_k"]["value"] is None and old["faithfulness"]["value"] is None
    assert old["latency_p50_s"]["value"] is None


def test_eval_runs_newest_first(client: TestClient) -> None:
    runs = client.get("/eval/runs", headers=H).json()["runs"]
    assert [r["run"] for r in runs][:1] in (["2026-12-07-router-on"], ["2026-12-07-router-off"])
    assert {r["run"] for r in runs} == {"2026-12-06-router-off", "2026-12-07-router-off", "2026-12-07-router-on"}


def test_eval_latest_defaults_to_current(client: TestClient) -> None:
    body = client.get("/eval/latest", headers=H).json()
    assert body["meta"]["run"] == "2026-12-07-router-on" and body["metrics"]["accuracy"]["part"] == 2
    assert set(body["rows"][0]) >= {"id", "outcome", "route", "faithfulness"} and "answer" not in body["rows"][0]


def test_eval_compare_defaults_and_flips(client: TestClient) -> None:
    body = client.get("/eval/compare", headers=H).json()
    assert body["a"]["meta"]["run"] == "2026-12-07-router-off" and body["b"]["meta"]["run"] == "2026-12-07-router-on"
    assert body["same_questions"] is True
    flips = {f["id"]: (f["before"], f["after"]) for f in body["flips"]}
    assert flips == {"Q01": ("wrong", "correct"), "Q02": ("correct", "partial")}
    assert [f["id"] for f in body["regressions"]] == ["Q02"]  # Q02 <= Q40 and got worse


def test_eval_compare_named_runs_and_unknown(client: TestClient) -> None:
    r = client.get("/eval/compare", params={"a": "2026-12-06-router-off", "b": "2026-12-07-router-on"}, headers=H)
    assert r.status_code == 200
    assert client.get("/eval/compare", params={"a": "../secret"}, headers=H).status_code == 404
    assert client.get("/eval/latest", params={"label": "nope"}, headers=H).status_code == 404


def test_graph_route_follows_the_access_level(client: TestClient) -> None:
    full = client.get("/graph", params={"access_level": "confidential"}, headers=H).json()
    assert full["counts"]["by_type"]["contract"] == 4
    internal = client.get("/graph", params={"access_level": "internal"}, headers=H).json()
    assert internal["counts"]["by_type"]["contract"] == 0 and internal["counts"]["by_type"]["machine"] == 3


def test_new_routes_need_the_key(client: TestClient) -> None:
    for path in ("/graph", "/eval/runs", "/eval/latest", "/eval/compare"):
        assert client.get(path).status_code == 401


# --- M9: GET /app/config ---------------------------------------------------------------------------------

def test_app_config_has_the_client_facts_the_web_app_shows(client: TestClient) -> None:
    from org_intel.api.app import get_model_names
    app.dependency_overrides[get_model_names] = lambda: {"llm": "big", "llm_light": "small", "embed": "e", "rerank": "r"}
    body = client.get("/app/config", headers=H).json()
    assert body["brand"] == "SoftNeurons" and body["site"] == "Kestrel Thermal, Plant 2"
    assert {r["label"]: r["access_level"] for r in body["roles"]} == {
        "Quality engineer": "internal", "Procurement manager": "confidential", "Administrator": "confidential"}
    assert body["default_role"] == "Procurement manager"
    assert body["uploads"] == {"max_mb": None, "allowed_extensions": [".pdf"]}  # the Knowledge page checks files first
    assert body["models"] == {"facts_summary": "big", "router_sql_answer": "big", "rewrite": "small", "embed": "e",
                              "rerank": "r"}
    assert body["failure_type_labels"]["numbers"] == "Numbers and totals"
    assert [i["question"] for i in body["open_items"] if i["question"]] == ["Q27"]
    assert client.get("/app/config").status_code == 401
