"""Ingestion pipeline: file -> hash check -> extract -> metadata -> chunk -> embed -> store -> latest flags.

M6 adds an optional enrichment step per document: a summary (stored as one extra "summary chunk" with
chunk_index -1, and in Postgres) and structured facts (rows in a Postgres table, per the doc type's config).

Stores, embedder and LLM steps come in as parameters (small Protocols), so unit tests run with fakes:
no Milvus, no Postgres, no network. The real wiring is in `scripts/ingest.py`.
"""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from org_intel.clients.base import Embedder
from org_intel.config.client_config import ClientConfig, StructuredConfig
from org_intel.ingestion.chunkers import context_line, get_chunker
from org_intel.ingestion.extractors import file_sha256, get_extractor, supported_extensions
from org_intel.ingestion.metadata import Revision, classify, enrich, latest_sources
from org_intel.ingestion.models import Chunk, Document
from org_intel.ingestion.structured import Extraction
from org_intel.stores.milvus_store import ChunkStore
from org_intel.stores.postgres_store import StructuredStore

SUMMARY_CHUNK_INDEX = -1  # the summary chunk of a document; normal chunks are 0, 1, 2 ...

INGESTED, SKIPPED, EMPTY = "ingested", "skipped", "empty"


@dataclass(frozen=True)
class FileResult:
    source: str
    doc_type: str
    status: str  # INGESTED | SKIPPED (same hash already stored) | EMPTY (no text found)
    chunks: int = 0  # chunks written in this run
    doc_no: str = ""
    facts: int = 0  # structured rows written to Postgres (M6)
    dropped: tuple[str, ...] = ()  # extracted values the grounding/type checks refused
    summarized: bool = False


class FactExtractor(Protocol):
    def extract(self, doc: Document, cfg: StructuredConfig) -> Extraction: ...


class DocSummarizer(Protocol):
    def summarise(self, doc: Document) -> str: ...


@dataclass
class Enrichment:
    """The M6 step. Leave it out (None) and ingestion behaves exactly as in M3."""

    store: StructuredStore
    extractor: FactExtractor
    summarizer: DocSummarizer | None = None  # None = no summaries


@dataclass
class IngestReport:
    files: list[FileResult] = field(default_factory=list)
    latest_updates: int = 0  # chunks whose is_latest flag changed

    def count(self, status: str) -> int:
        return sum(1 for f in self.files if f.status == status)

    def by_doc_type(self) -> dict[str, Counter]:
        """{doc_type: Counter(ingested=.., skipped=.., empty=.., chunks=..)}"""
        table: dict[str, Counter] = {}
        for f in self.files:
            row = table.setdefault(f.doc_type, Counter())
            row[f.status] += 1
            row["chunks"] += f.chunks
        return dict(sorted(table.items()))


def find_files(folder: Path) -> list[Path]:
    """Files in `folder` (not subfolders) that an extractor can read, in name order."""
    extensions = supported_extensions()
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in extensions)


def summary_chunk(doc: Document, summary: str) -> Chunk:
    """The document's summary as one extra chunk, so theme questions can search summaries only."""
    return Chunk(id=f"{doc.file_hash}-summary", text=f"{context_line(doc)}\nSummary: {summary}",
                 chunk_index=SUMMARY_CHUNK_INDEX, page=1, source=doc.source, file_hash=doc.file_hash,
                 doc_no=doc.doc_no, title=doc.title, doc_type=doc.doc_type, department=doc.department,
                 date=doc.date, version=doc.version, is_latest=doc.is_latest, access_level=doc.access_level)


def _already_stored(path: Path, store: ChunkStore, enrichment: Enrichment | None) -> bool:
    file_hash = file_sha256(path.read_bytes())
    if store.file_hash_of(path.name) != file_hash:
        return False
    return enrichment is None or enrichment.store.file_hash_of(path.name) == file_hash


def ingest_file(path: Path, config: ClientConfig, store: ChunkStore, embedder: Embedder,
                enrichment: Enrichment | None = None) -> FileResult:
    """Ingest one file, unless every store already holds this exact version of it."""
    if _already_stored(path, store, enrichment):
        return FileResult(path.name, classify(path.name, config), SKIPPED)

    doc = enrich(get_extractor(path).extract(path), config)
    chunker = get_chunker(config.doc_types[doc.doc_type], config.ingestion)
    chunks = chunker.chunk(doc)
    if not chunks:
        return FileResult(doc.source, doc.doc_type, EMPTY, doc_no=doc.doc_no)

    summary = ""
    if enrichment and enrichment.summarizer:
        summary = enrichment.summarizer.summarise(doc)
        if summary:
            chunks = [*chunks, summary_chunk(doc, summary)]

    vectors = embedder.embed_documents([c.text for c in chunks])  # cached + 429 retry (M1)
    store.replace_document(doc.source, chunks, vectors)

    extraction = Extraction("", [])
    if enrichment:  # Postgres last: its hash means "this file is complete in both stores"
        structured = config.doc_types[doc.doc_type].structured
        if structured:
            extraction = enrichment.extractor.extract(doc, structured)
        enrichment.store.replace_document(doc, summary, structured.table if structured else None, extraction.rows)
    return FileResult(doc.source, doc.doc_type, INGESTED, len(chunks), doc.doc_no, len(extraction.rows),
                      tuple(extraction.dropped), bool(summary))


def refresh_latest(doc_nos: set[str], store: ChunkStore, structured: StructuredStore | None = None) -> int:
    """For each doc_no, flag the newest stored revision as latest and the others not (in every store)."""
    changed = 0
    for doc_no in sorted(doc_nos):
        revisions = [Revision(r["source"], doc_no, r["date"], r["version"]) for r in store.revisions(doc_no)]
        latest = latest_sources(revisions).get(doc_no)
        if latest:
            changed += store.set_latest(doc_no, latest)
            if structured:
                structured.set_latest(doc_no, latest)
    return changed


def ingest_folder(folder: Path, config: ClientConfig, store: ChunkStore, embedder: Embedder,
                  enrichment: Enrichment | None = None) -> IngestReport:
    report = IngestReport()
    if enrichment:
        enrichment.store.ensure_schema()
    for path in find_files(folder):
        report.files.append(ingest_file(path, config, store, embedder, enrichment))
    touched = {f.doc_no for f in report.files if f.status == INGESTED}
    report.latest_updates = refresh_latest(touched, store, enrichment.store if enrichment else None)
    return report
