"""Ingestion into the real Milvus (needs ./dev.ps1 up). Uses a throwaway collection, dropped at the end.

A tiny fake embedder keeps the test free of the NVIDIA API: it checks storage, flags and both
search types, not embedding quality.
"""

import hashlib
import uuid
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from org_intel.config.client_config import load_client_config
from org_intel.config.settings import get_settings
from org_intel.ingestion.pipeline import INGESTED, SKIPPED, ingest_folder
from org_intel.stores.milvus_store import MilvusChunkStore

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[1]
DIM = 16


class HashEmbedder:
    """Deterministic bag-of-words vectors: same text, same vector."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        vec = [0.0] * DIM
        for word in text.lower().split():
            vec[int(hashlib.md5(word.encode()).hexdigest(), 16) % DIM] += 1.0
        return vec


def _pdf(path: Path, doc_no: str, rev: str, date: str, body: list[str], classification: str = "Internal") -> None:
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    c.setTitle(f"Specification {doc_no}")
    lines = [f"Doc No: {doc_no}   Rev: {rev}   Effective: {date}   Classification: {classification}", *body]
    for i, line in enumerate(lines):
        c.drawString(72, 780 - 16 * i, line)
    c.save()


@pytest.fixture
def store():
    settings = get_settings()
    s = MilvusChunkStore(settings.milvus_uri, f"test_ingest_{uuid.uuid4().hex[:8]}")
    yield s
    s.drop()
    s.close()


def test_ingest_search_and_latest_flags(tmp_path: Path, store: MilvusChunkStore) -> None:
    config = load_client_config(ROOT / "config" / "client.yaml")
    table = ["1. Technical data", "Part code HX-4421", "Torque for tie-bolts {} Nm", "Gasket GK-118 (EPDM)"]
    _pdf(tmp_path / "SPEC-HX-4421_RevA.pdf", "SPEC-HX-4421", "A", "2025-11-03", [*table[:2], table[2].format(45), table[3]])
    _pdf(tmp_path / "SPEC-HX-4421_RevB.pdf", "SPEC-HX-4421", "B", "2026-09-15", [*table[:2], table[2].format(52), table[3]])
    _pdf(tmp_path / "SPEC-HX-4412.pdf", "SPEC-HX-4412", "C", "2026-04-10", ["1. Technical data", "Part code HX-4412", "Brazed plate design", "Torque for tie-bolts 38 Nm"])

    report = ingest_folder(tmp_path, config, store, HashEmbedder())
    assert [f.status for f in report.files] == [INGESTED] * 3
    assert store.count() == 9  # 3 rows per spec

    # Only Rev B is latest for HX-4421; HX-4412 is untouched
    assert store.count('source == "SPEC-HX-4421_RevA.pdf" and is_latest == false') == 3
    assert store.count("is_latest == true") == 6

    # Keyword (BM25) search with the latest-only filter finds the Rev B torque row
    hits = store.search_keywords("torque tie-bolts HX-4421", limit=3, filter_expr="is_latest == true")
    assert hits[0]["source"] == "SPEC-HX-4421_RevB.pdf"
    assert "52 Nm" in hits[0]["text"]

    # Dense search with an identical vector returns that exact chunk first
    target = store.query('source == "SPEC-HX-4412.pdf" and chunk_index == 2', ["text"])[0]["text"]
    dense = store.search_dense(HashEmbedder().embed_query(target), limit=1)
    assert dense[0]["text"] == target

    # Second run: everything skipped, nothing duplicated
    again = ingest_folder(tmp_path, config, store, HashEmbedder())
    assert [f.status for f in again.files] == [SKIPPED] * 3
    assert store.count() == 9
