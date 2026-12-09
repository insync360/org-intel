"""The ingestion pipeline with an in-memory store and a fake embedder: no Milvus, no network."""

from dataclasses import replace
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.ingestion.models import Chunk
from org_intel.ingestion.pipeline import EMPTY, INGESTED, SKIPPED, find_files, ingest_folder, remove_document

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

    def delete_document(self, source: str) -> None:
        self.chunks = {k: c for k, c in self.chunks.items() if c.source != source}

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


def test_removing_the_latest_revision_makes_the_older_one_latest_again(folder: Path, config: ClientConfig) -> None:
    # The M10 mistake: a test upload read as a newer revision of a real document. Removing it restores the real one.
    store = FakeStore()
    ingest_folder(folder, config, store, FakeEmbedder())
    assert remove_document("SOP-QA-009_Rev2.pdf", "SOP-QA-009", store) == "SOP-QA-009_Rev1.pdf"
    assert store.latest_by_source() == {"SOP-QA-009_Rev1.pdf": True}
    assert remove_document("SOP-QA-009_Rev1.pdf", "SOP-QA-009", store) is None
    assert store.chunks == {}


def test_a_copy_under_another_name_never_shares_passage_ids(folder: Path, config: ClientConfig) -> None:
    # Ids used to be "<file hash>-<n>": two files with the same bytes collided, and removing one removed the other's
    import shutil
    shutil.copy(folder / "SOP-QA-009_Rev1.pdf", folder / "COPY.pdf")
    store = FakeStore()
    ingest_folder(folder, config, store, FakeEmbedder())
    copy_ids = {k for k, c in store.chunks.items() if c.source == "COPY.pdf"}
    original_ids = {k for k, c in store.chunks.items() if c.source == "SOP-QA-009_Rev1.pdf"}
    assert copy_ids and original_ids and not copy_ids & original_ids


def test_pdf_without_text_is_reported_empty(tmp_path: Path, config: ClientConfig) -> None:
    c = canvas.Canvas(str(tmp_path / "scan.pdf"), pagesize=A4, invariant=1)
    c.showPage()
    c.save()
    store = FakeStore()
    report = ingest_folder(tmp_path, config, store, FakeEmbedder())
    assert [f.status for f in report.files] == [EMPTY]
    assert store.chunks == {}


# --- enrichment (M6): summary chunk + structured facts ---------------------------------

from org_intel.ingestion.pipeline import SUMMARY_CHUNK_INDEX, Enrichment  # noqa: E402
from org_intel.ingestion.structured import Extraction  # noqa: E402


class FakeFacts:
    """Implements the StructuredStore Protocol in memory."""

    def __init__(self) -> None:
        self.docs: dict[str, dict] = {}
        self.latest: list[tuple[str, str]] = []
        self.schema_ready = False

    def ensure_schema(self) -> None:
        self.schema_ready = True

    def file_hash_of(self, source: str) -> str | None:
        return self.docs.get(source, {}).get("hash")

    def replace_document(self, doc, summary, table, rows, links=None) -> None:
        self.docs[doc.source] = {"hash": doc.file_hash, "summary": summary, "table": table, "rows": rows}

    def set_latest(self, doc_no: str, latest_source: str) -> int:
        self.latest.append((doc_no, latest_source))
        return 1

    def count(self, table: str) -> int:
        return len(self.docs)


class FakeExtractor:
    def __init__(self) -> None:
        self.calls = 0

    def extract(self, doc, cfg) -> Extraction:
        self.calls += 1
        return Extraction(cfg.table, [{"supplier": "X"}], ["one value dropped"])


class FakeSummarizer:
    def summarise(self, doc) -> str:
        return f"Summary of {doc.doc_no}."


def test_enrichment_adds_summary_chunk_and_facts(folder: Path, config: ClientConfig) -> None:
    store, facts, extractor = FakeStore(), FakeFacts(), FakeExtractor()
    enrichment = Enrichment(facts, extractor, FakeSummarizer())
    report = ingest_folder(folder, config, store, FakeEmbedder(), enrichment)

    assert facts.schema_ready
    summaries = [c for c in store.chunks.values() if c.chunk_index == SUMMARY_CHUNK_INDEX]
    assert len(summaries) == 2 and summaries[0].text.endswith("Summary: Summary of SOP-QA-009.")
    assert facts.docs["SOP-QA-009_Rev2.pdf"]["summary"] == "Summary of SOP-QA-009."
    assert facts.docs["SOP-QA-009_Rev2.pdf"]["table"] is None  # SOPs have no structured config
    assert extractor.calls == 0
    assert all(f.summarized and f.facts == 0 for f in report.files)
    assert ("SOP-QA-009", "SOP-QA-009_Rev2.pdf") in facts.latest  # is_latest kept in step in Postgres


def test_structured_doc_type_gets_facts(tmp_path: Path, config: ClientConfig) -> None:
    c = canvas.Canvas(str(tmp_path / "CTR-2026-099.pdf"), pagesize=A4, invariant=1)
    c.drawString(72, 780, "Doc No: CTR-2026-099   Rev: 1   Effective: 2026-01-01   Classification: Confidential")
    c.drawString(72, 760, "1. Parties")
    c.drawString(72, 740, "Supplier X")
    c.save()
    facts, extractor = FakeFacts(), FakeExtractor()
    report = ingest_folder(tmp_path, config, FakeStore(), FakeEmbedder(), Enrichment(facts, extractor))

    assert extractor.calls == 1
    assert facts.docs["CTR-2026-099.pdf"]["table"] == "contracts"
    assert report.files[0].facts == 1 and report.files[0].dropped == ("one value dropped",)
    assert report.files[0].summarized is False  # no summarizer given


def test_file_is_reingested_when_postgres_lacks_it(folder: Path, config: ClientConfig) -> None:
    store = FakeStore()
    ingest_folder(folder, config, store, FakeEmbedder())  # M5-style run: Milvus only
    facts = FakeFacts()
    report = ingest_folder(folder, config, store, FakeEmbedder(), Enrichment(facts, FakeExtractor(), FakeSummarizer()))
    assert report.count(INGESTED) == 2 and len(facts.docs) == 2
    again = ingest_folder(folder, config, store, FakeEmbedder(), Enrichment(facts, FakeExtractor(), FakeSummarizer()))
    assert again.count(SKIPPED) == 2


# --- M8: stages an upload page shows live ---------------------------------------------------------

from org_intel.ingestion.pipeline import STAGES, ingest_one  # noqa: E402


def _contract_pdf(path: Path, rev: str = "1", date: str = "2026-01-01") -> Path:
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    c.drawString(72, 780, f"Doc No: CTR-2026-099   Rev: {rev}   Effective: {date}   Classification: Confidential")
    c.drawString(72, 760, "1. Parties")
    c.drawString(72, 740, "Supplier X")
    c.save()
    return path


def _recorder():
    seen: list[tuple[str, str, str]] = []
    return seen, lambda stage, status, detail: seen.append((stage, status, detail))


def _final(seen) -> dict[str, tuple[str, str]]:
    return {stage: (status, detail) for stage, status, detail in seen}


def test_upload_reports_the_seven_stages_in_order(tmp_path: Path, config: ClientConfig) -> None:
    seen, on_stage = _recorder()
    pdf = _contract_pdf(tmp_path / "CTR-2026-099.pdf")
    result = ingest_one(pdf, config, FakeStore(), FakeEmbedder(), Enrichment(FakeFacts(), FakeExtractor(), FakeSummarizer()),
                        on_stage)

    assert result.status == INGESTED
    started = [stage for stage, status, _ in seen if status == "running"]
    assert started == list(STAGES)  # each stage starts in the design's order
    final = _final(seen)
    assert all(status == "done" for status, _ in final.values())
    assert final["classify"][1].startswith("Doc No CTR-2026-099, revision 1, effective 2026-01-01, confidential")
    assert final["facts"][1] == "1 contracts rows; 1 values refused by the checks"
    assert final["chunk"][1].endswith("passages") and final["embed"][1].endswith("vectors")
    assert "the latest revision" in final["store"][1]


def test_doc_type_without_facts_skips_that_stage(folder: Path, config: ClientConfig) -> None:
    seen, on_stage = _recorder()
    ingest_one(folder / "SOP-QA-009_Rev2.pdf", config, FakeStore(), FakeEmbedder(), Enrichment(FakeFacts(), FakeExtractor()),
               on_stage)
    final = _final(seen)
    assert final["facts"] == ("skipped", "no fact table for this document type")
    assert final["summary"] == ("skipped", "summaries off")


def test_same_file_again_is_skipped_at_every_stage(tmp_path: Path, config: ClientConfig) -> None:
    store, facts = FakeStore(), FakeFacts()
    pdf = _contract_pdf(tmp_path / "CTR-2026-099.pdf")
    ingest_one(pdf, config, store, FakeEmbedder(), Enrichment(facts, FakeExtractor()))
    seen, on_stage = _recorder()
    assert ingest_one(pdf, config, store, FakeEmbedder(), Enrichment(facts, FakeExtractor()), on_stage).status == SKIPPED
    assert [(s, st) for s, st, _ in seen] == [(s, "skipped") for s in STAGES]


def test_empty_pdf_fails_at_chunk(tmp_path: Path, config: ClientConfig) -> None:
    c = canvas.Canvas(str(tmp_path / "scan.pdf"), pagesize=A4, invariant=1)
    c.showPage()
    c.save()
    seen, on_stage = _recorder()
    assert ingest_one(tmp_path / "scan.pdf", config, FakeStore(), FakeEmbedder(), None, on_stage).status == EMPTY
    final = _final(seen)
    assert final["chunk"][0] == "failed" and "no text found" in final["chunk"][1]
    assert final["store"] == ("skipped", "not reached")


def test_crash_in_facts_marks_that_stage_failed_and_writes_nothing(tmp_path: Path, config: ClientConfig) -> None:
    class BrokenExtractor:
        def extract(self, doc, cfg):
            raise RuntimeError("model unavailable")

    store, facts = FakeStore(), FakeFacts()
    seen, on_stage = _recorder()
    with pytest.raises(RuntimeError):
        ingest_one(_contract_pdf(tmp_path / "CTR-2026-099.pdf"), config, store, FakeEmbedder(),
                   Enrichment(facts, BrokenExtractor()), on_stage)
    assert _final(seen)["facts"] == ("failed", "RuntimeError: model unavailable")
    assert store.chunks == {} and facts.docs == {}  # nothing half-written


def test_older_revision_uploaded_after_newer_is_reported(folder: Path, config: ClientConfig) -> None:
    store = FakeStore()
    ingest_one(folder / "SOP-QA-009_Rev2.pdf", config, store, FakeEmbedder())
    seen, on_stage = _recorder()
    ingest_one(folder / "SOP-QA-009_Rev1.pdf", config, store, FakeEmbedder(), None, on_stage)
    assert "an older revision" in _final(seen)["store"][1] and "1 other revision" in _final(seen)["store"][1]
