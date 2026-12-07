"""M8 Part C: the real graph from the real fact tables (needs up, db-setup and ingest with the components table),
and /eval/latest on the committed results."""

import pytest

from org_intel.config.client_config import load_client_config
from org_intel.config.settings import get_settings
from org_intel.graph.builder import build_graph

pytestmark = pytest.mark.integration
ALL = ["public", "internal", "confidential"]


@pytest.fixture(scope="module")
def parts():
    from org_intel.stores.postgres_store import build_postgres_store
    settings = get_settings()
    config = load_client_config(settings.client_config_path)
    store = build_postgres_store(settings, config)
    try:
        if not store.fact_rows(config.graph.components.table, ALL):
            pytest.skip("no component rows: run ./dev.ps1 ingest data/samples --rebuild")
    except Exception as exc:
        pytest.skip(f"Postgres not available: {type(exc).__name__}: {exc}")
    return store, config.graph


def _graph(parts, levels):
    store, g = parts
    return build_graph(store.fact_rows(g.defects.table, levels), store.fact_rows(g.components.table, levels),
                       store.fact_rows(g.contracts.table, levels), g)


def _path(graph, *labels):
    """True if consecutive labels are joined by a link (in that direction)."""
    ids = {n["label"]: n["id"] for n in graph["nodes"]}
    links = {(lk["source"], lk["target"]) for lk in graph["links"]}
    return all(a in ids and b in ids and (ids[a], ids[b]) in links for a, b in zip(labels, labels[1:]))


def test_q18_path_and_the_gasket_chain(parts) -> None:
    g = _graph(parts, ALL)
    castings = next(n["label"] for n in g["nodes"] if n["type"] == "component" and "CF8M" in n["label"])
    assert _path(g, "CNC-07", "VB-2207", castings, "Ostrava Precision Castings s.r.o.", "CTR-2025-021")
    assert _path(g, "ASSY-1", "HX-4421", "GK-118", "Nordseal GmbH", "CTR-2025-014")
    assert _path(g, "HX-4421", "TB-M16", "Lakeside Fasteners Inc.", "CTR-2026-009")
    by_type = g["counts"]["by_type"]
    assert by_type["machine"] == 5 and by_type["part"] == 3 and by_type["contract"] == 4


def test_internal_graph_has_no_contracts(parts) -> None:
    g = _graph(parts, ["public", "internal"])
    assert g["counts"]["by_type"]["contract"] == 0 and g["counts"]["by_type"]["machine"] == 5


def test_eval_latest_reads_a_committed_run() -> None:
    from org_intel.evaluation.proof import ResultsFolder, run_view
    settings = get_settings()
    config = load_client_config(settings.client_config_path)
    folder = ResultsFolder(config.evaluation.results_dir)
    run = folder.latest(config.evaluation.proof.current)
    assert run is not None
    view = run_view(folder.load(run))
    assert view["metrics"]["accuracy"]["whole"] == view["summary"]["overall"]["answerable"]
