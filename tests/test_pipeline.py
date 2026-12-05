"""The ingestion pipeline with an in-memory store and a fake embedder: no Milvus, no network."""

from dataclasses import replace
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.ingestion.models import Chunk
from org_intel.ingestion.pipeline import EMPTY, INGESTED, SKIPPED, find_files, ingest_folder

ROOT = Path(__file__).resolve().parents[1]


class FakeStore:
    """Implements the ChunkStore Protocol with a dict: chunk id -> Chunk."""

    def __init__(self) -> None:
        self.chunks: dict[str, Chunk] = {}
        self.replaced: list[str] = []

    def file_hash_of(self, source: str) -> str | None:
        return next((c.file_hash for c in self.chunks.values() if c.source == source), None)

    def replace_document(self, source: str, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        assert len(chunks) == len(vectors)
        self.chunks = {k: c for k, c in self.chunks.items() if c.source != source}
        self.chunks.update({c.id: c for c in chunks})
        self.replaced.append(source)

    def revisions(self, doc_no: str) -> list[dict[str, str]]:
        firsts = [c for c in self.chunks.values() if c.doc_no == doc_no and c.chunk_index == 0]
        return [{"source": c.source, "date": c.date, "version": c.version} for c in firsts]

    def set_latest(self, doc_no: str, latest_source: str) -> int:
        changed = 0
        for key, c in self.chunks.items():
            want = c.source == latest_source
            if c.doc_no == doc_no and c.is_latest != want:
                self.chunks[key] = replace(c, is_latest=want)
                changed += 1
        return changed

    def latest_by_source(self) -> dict[str, bool]:
        return {c.source: c.is_latest for c in self.chunks.values()}


class FakeEmbedder:
    def __init__(self) -> None:
        self.calls = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        return [[float(len(t)), 1.0] for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return [float(len(text)), 1.0]


def _pdf(path: Path, rev: str, date: str, body: list[str]) -> Path:
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    c.setTitle("Torque Verification")
    lines = [f"Doc No: SOP-QA-009   Rev: {rev}   Effective: {date}   Classification: Internal", *body]
    for i, line in enumerate(lines):
        c.drawString(72, 780 - 16 * i, line)
    c.save()
    return path


@pytest.fixture
def config() -> ClientConfig:
    return load_client_config(ROOT / "config" / "client.yaml")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    _pdf(tmp_path / "SOP-QA-009_Rev1.pdf", "1", "2025-01-01", ["1. Purpose", "Old purpose", "2. Scope", "Old scope"])
    _pdf(tmp_path / "SOP-QA-009_Rev2.pdf", "2", "2026-01-01", ["1. Purpose", "New purpose"])
    (tmp_path / "notes.txt").write_text("not a supported type", encoding="utf-8")
    return tmp_path


def test_find_files_only_supported_types(folder: Path) -> None:
    assert [p.name for p in find_files(folder)] == ["SOP-QA-009_Rev1.pdf", "SOP-QA-009_Rev2.pdf"]


def test_first_run_ingests_everything_and_flags_latest(folder: Path, config: ClientConfig) -> None:
    store, embedder = FakeStore(), FakeEmbedder()
    report = ingest_folder(folder, config, store, embedder)

    assert [f.status for f in report.files] == [INGESTED, INGESTED]
    assert [f.chunks for f in report.files] == [2, 1]
    assert report.by_doc_type()["sop"][INGESTED] == 2
    assert store.latest_by_source() == {"SOP-QA-009_Rev1.pdf": False, "SOP-QA-009_Rev2.pdf": True}
    assert report.latest_updates == 2  # Rev 1's two chunks


def test_second_run_skips_unchanged_files(folder: Path, config: ClientConfig) -> None:
    store, embedder = FakeStore(), FakeEmbedder()
    ingest_folder(folder, config, store, embedder)
    calls_after_first = embedder.calls

    report = ingest_folder(folder, config, store, embedder)
    assert [f.status for f in report.files] == [SKIPPED, SKIPPED]
    assert embedder.calls == calls_after_first  # nothing embedded again
    assert report.latest_updates == 0


def test_changed_file_is_reingested_and_old_chunks_replaced(folder: Path, config: ClientConfig) -> None:
    store = FakeStore()
    ingest_folder(folder, config, store, FakeEmbedder())
    _pdf(folder / "SOP-QA-009_Rev1.pdf", "1", "2025-01-01", ["1. Purpose", "Corrected purpose"])

    report = ingest_folder(folder, config, store, FakeEmbedder())
    assert [f.status for f in report.files] == [INGESTED, SKIPPED]
    rev1 = [c for c in store.chunks.values() if c.source == "SOP-QA-009_Rev1.pdf"]
    assert len(rev1) == 1 and "Corrected purpose" in rev1[0].text
    assert rev1[0].is_latest is False  # still the older revision


def test_new_revision_arriving_later_demotes_the_old_one(folder: Path, config: ClientConfig) -> None:
    store = FakeStore()
    (folder / "SOP-QA-009_Rev2.pdf").rename(folder.parent / "held_back.pdf")
    ingest_folder(folder, config, store, FakeEmbedder())
    assert store.latest_by_source() == {"SOP-QA-009_Rev1.pdf": True}

    (folder.parent / "held_back.pdf").rename(folder / "SOP-QA-009_Rev2.pdf")
    ingest_folder(folder, config, store, FakeEmbedder())
    assert store.latest_by_source() == {"SOP-QA-009_Rev1.pdf": False, "SOP-QA-009_Rev2.pdf": True}


def test_pdf_without_text_is_reported_empty(tmp_path: Path, config: ClientConfig) -> None:
    c = canvas.Canvas(str(tmp_path / "scan.pdf"), pagesize=A4, invariant=1)
    c.showPage()
    c.save()
    store = FakeStore()
    report = ingest_folder(tmp_path, config, store, FakeEmbedder())
    assert [f.status for f in report.files] == [EMPTY]
    assert store.chunks == {}
