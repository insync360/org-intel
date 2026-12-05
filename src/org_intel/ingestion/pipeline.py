"""Ingestion pipeline: file -> hash check -> extract -> metadata -> chunk -> embed -> store -> latest flags.

Store and embedder come in as parameters (small Protocols), so unit tests run with fakes:
no Milvus, no network. The real wiring is in `scripts/ingest.py`.
"""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from org_intel.clients.base import Embedder
from org_intel.config.client_config import ClientConfig
from org_intel.ingestion.chunkers import get_chunker
from org_intel.ingestion.extractors import file_sha256, get_extractor, supported_extensions
from org_intel.ingestion.metadata import Revision, classify, enrich, latest_sources
from org_intel.stores.milvus_store import ChunkStore

INGESTED, SKIPPED, EMPTY = "ingested", "skipped", "empty"


@dataclass(frozen=True)
class FileResult:
    source: str
    doc_type: str
    status: str  # INGESTED | SKIPPED (same hash already stored) | EMPTY (no text found)
    chunks: int = 0  # chunks written in this run
    doc_no: str = ""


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


def ingest_file(path: Path, config: ClientConfig, store: ChunkStore, embedder: Embedder) -> FileResult:
    """Ingest one file, unless the store already holds this exact version of it."""
    if store.file_hash_of(path.name) == file_sha256(path.read_bytes()):
        return FileResult(path.name, classify(path.name, config), SKIPPED)

    doc = enrich(get_extractor(path).extract(path), config)
    chunker = get_chunker(config.doc_types[doc.doc_type], config.ingestion)
    chunks = chunker.chunk(doc)
    if not chunks:
        return FileResult(doc.source, doc.doc_type, EMPTY, doc_no=doc.doc_no)

    vectors = embedder.embed_documents([c.text for c in chunks])  # cached + 429 retry (M1)
    store.replace_document(doc.source, chunks, vectors)
    return FileResult(doc.source, doc.doc_type, INGESTED, len(chunks), doc.doc_no)


def refresh_latest(doc_nos: set[str], store: ChunkStore) -> int:
    """For each doc_no, flag the newest stored revision as latest and the others not."""
    changed = 0
    for doc_no in sorted(doc_nos):
        revisions = [Revision(r["source"], doc_no, r["date"], r["version"]) for r in store.revisions(doc_no)]
        latest = latest_sources(revisions).get(doc_no)
        if latest:
            changed += store.set_latest(doc_no, latest)
    return changed


def ingest_folder(folder: Path, config: ClientConfig, store: ChunkStore, embedder: Embedder) -> IngestReport:
    report = IngestReport()
    for path in find_files(folder):
        report.files.append(ingest_file(path, config, store, embedder))
    touched = {f.doc_no for f in report.files if f.status == INGESTED}
    report.latest_updates = refresh_latest(touched, store)
    return report
