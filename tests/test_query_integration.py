"""Query-time store features on the real Milvus (needs ./dev.ps1 up): hybrid search with latest-only
and access filters, and exact-code matching. Throwaway collection, stand-in embedder, no NVIDIA calls.
"""

import uuid
from pathlib import Path

import pytest

from org_intel.config.client_config import load_client_config
from org_intel.config.settings import get_settings
from org_intel.ingestion.pipeline import ingest_folder
from org_intel.query.retriever import EXACT_ID, HybridRetriever, build_filter
from org_intel.stores.milvus_store import MilvusChunkStore
from test_ingest_integration import HashEmbedder, _pdf

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    folder = tmp_path_factory.mktemp("docs")
    _pdf(folder / "SPEC-HX-4421_RevA.pdf", "SPEC-HX-4421", "A", "2025-11-03",
         ["1. Technical data", "Part code HX-4421", "Torque for tie-bolts 45 Nm", "Plates 40 pieces"])
    _pdf(folder / "SPEC-HX-4421_RevB.pdf", "SPEC-HX-4421", "B", "2026-09-15",
         ["1. Technical data", "Part code HX-4421", "Torque for tie-bolts 52 Nm", "Plates 40 pieces"])
    _pdf(folder / "SPEC-HX-4412.pdf", "SPEC-HX-4412", "C", "2026-04-10",
         ["1. Technical data", "Part code HX-4412", "Torque for mounting studs 28 Nm", "Brazed plates"])
    # A confidential contract: hidden from "internal" users
    _pdf(folder / "CTR-2026-009.pdf", "CTR-2026-009", "1", "2026-02-01", ["1. Scope", "Tie-bolts for HX-4421"],
         classification="Confidential")

    settings = get_settings()
    s = MilvusChunkStore(settings.milvus_uri, f"test_query_{uuid.uuid4().hex[:8]}")
    ingest_folder(folder, load_client_config(ROOT / "config" / "client.yaml"), s, HashEmbedder())
    yield s
    s.drop()
    s.close()


@pytest.fixture(scope="module")
def retrieval():
    return load_client_config(ROOT / "config" / "client.yaml").retrieval


def test_hybrid_search_only_returns_latest_and_allowed(store: MilvusChunkStore, retrieval) -> None:
    q = "torque for tie-bolts HX-4421"
    hits = store.hybrid_search(HashEmbedder().embed_query(q), q, 20, build_filter("internal", retrieval), retrieval.rrf_k)
    sources = {h["source"] for h in hits}
    assert "SPEC-HX-4421_RevB.pdf" in sources
    assert "SPEC-HX-4421_RevA.pdf" not in sources  # not latest
    assert "CTR-2026-009.pdf" not in sources  # confidential


def test_confidential_user_sees_the_contract(store: MilvusChunkStore, retrieval) -> None:
    hits = store.chunks_containing("HX-4421", 20, build_filter("confidential", retrieval))
    assert "CTR-2026-009.pdf" in {h["source"] for h in hits}


def test_exact_code_never_matches_the_look_alike(store: MilvusChunkStore) -> None:
    sources = {h["source"] for h in store.chunks_containing("HX-4421", 50)}
    assert "SPEC-HX-4412.pdf" not in sources
    assert {"SPEC-HX-4421_RevA.pdf", "SPEC-HX-4421_RevB.pdf"} <= sources


def test_id_exists(store: MilvusChunkStore) -> None:
    assert store.id_exists("HX-4412")
    assert not store.id_exists("HX-4471")


def test_retriever_adds_exact_code_matches(store: MilvusChunkStore, retrieval) -> None:
    # top_k=2: hybrid search alone returns 2 chunks; the code path must add HX-4412 chunks on top
    retriever = HybridRetriever(store, HashEmbedder(), retrieval.model_copy(update={"top_k": 2}))
    without_code = retriever.retrieve("part code", [], "internal")
    with_code = retriever.retrieve("part code", ["HX-4412"], "internal")
    added = [c for c in with_code if c.found_by == EXACT_ID]
    assert len(without_code) == 2
    assert added and all(c.source == "SPEC-HX-4412.pdf" for c in added)
    assert all(c.source != "SPEC-HX-4421_RevA.pdf" for c in with_code)
