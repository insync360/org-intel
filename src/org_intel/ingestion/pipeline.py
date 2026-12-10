"""Ingestion pipeline: file -> hash check -> extract -> metadata -> chunk -> embed -> store -> latest flags.

M6 adds an optional enrichment step per document: a summary (stored as one extra "summary chunk" with
chunk_index -1, and in Postgres) and structured facts (rows in a Postgres table, per the doc type's config).

M8 reports progress: an optional `on_stage(stage, status, detail)` callback hears about the 7 stages
(extract, classify, chunk, facts, summary, embed, store) as they happen, so an upload page can show them live.

Stores, embedder and LLM steps come in as parameters (small Protocols), so unit tests run with fakes:
no Milvus, no Postgres, no network. The real wiring is in `scripts/ingest.py`.
"""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from org_intel.clients.base import Embedder
from org_intel.config.client_config import ClientConfig, StructuredConfig
from org_intel.ingestion.chunkers import context_line, get_chunker
from org_intel.ingestion.extractors import file_sha256, get_extractor, supported_extensions
from org_intel.ingestion.metadata import Revision, classify, enrich, latest_sources
from org_intel.ingestion.models import Chunk, Document, chunk_id
from org_intel.ingestion.structured import Extraction
from org_intel.stores.milvus_store import ChunkStore
from org_intel.stores.postgres_store import StructuredStore
from org_intel.clients.http import ModelApiError
from org_intel.ingestion.graph_links import GraphLinkExtractor

SUMMARY_CHUNK_INDEX = -1  # the summary chunk of a document; normal chunks are 0, 1, 2 ...

INGESTED, SKIPPED, EMPTY = "ingested", "skipped", "empty"

# M8: the stages an upload page shows, in order, and their states
STAGES = ("extract", "classify", "chunk", "facts", "summary", "embed", "store")
WAITING, RUNNING, DONE, STAGE_SKIPPED, FAILED = "waiting", "running", "done", "skipped", "failed"
StageCallback = Callable[[str, str, str], None]  # (stage, status, detail)


class StageReporter:
    """Tells `on_stage` what happens; remembers the running stage so a crash can be blamed on it."""

    def __init__(self, on_stage: StageCallback | None) -> None:
        self._on_stage = on_stage
        self.current: str | None = None

    def start(self, stage: str, detail: str = "") -> None:
        self.current = stage
        self._send(stage, RUNNING, detail)

    def done(self, stage: str, detail: str = "") -> None:
        self.current = None
        self._send(stage, DONE, detail)

    def skip(self, stages: tuple[str, ...] | list[str], detail: str) -> None:
        for stage in stages:
            self._send(stage, STAGE_SKIPPED, detail)

    def fail(self, stage: str, detail: str) -> None:
        self.current = None
        self._send(stage, FAILED, detail)

    def _send(self, stage: str, status: str, detail: str) -> None:
        if self._on_stage:
            self._on_stage(stage, status, detail)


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
    graph: GraphLinkExtractor | None = None  # M12.1: entities and links of any document; None = graph from facts only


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
    return Chunk(id=chunk_id(doc, "summary"), text=f"{context_line(doc)}\nSummary: {summary}",
                 chunk_index=SUMMARY_CHUNK_INDEX, page=1, source=doc.source, file_hash=doc.file_hash,
                 doc_no=doc.doc_no, title=doc.title, doc_type=doc.doc_type, department=doc.department,
                 date=doc.date, version=doc.version, is_latest=doc.is_latest, access_level=doc.access_level)


def reader_for(path: Path, config: ClientConfig):  # noqa: ANN201 - an Extractor
    """M12.2: the extractor for this file, reading the way its doc type asks (doc_types.<type>.pdf_text, else
    ingestion.pdf_text), marked with the current reading version."""
    mode = config.doc_types[classify(path.name, config)].pdf_text or config.ingestion.pdf_text
    return get_extractor(path, mode, config.ingestion.reading_version, config.ingestion.table_min_rows)


def already_stored(path: Path, config: ClientConfig, store: ChunkStore, enrichment: Enrichment | None) -> bool:
    """Every store holds this exact file, read the current way (M12.2: config ingestion.reading_version)."""
    file_hash = file_sha256(path.read_bytes(), config.ingestion.reading_version)
    if store.file_hash_of(path.name) != file_hash:
        return False
    return enrichment is None or enrichment.store.file_hash_of(path.name) == file_hash


def header_text(doc: Document) -> str:
    """What was read from the document header, in words (the upload page's classify detail)."""
    parts = [f"Doc No {doc.doc_no or '?'}", f"revision {doc.version or '?'}", f"effective {doc.date or '?'}",
             doc.access_level or "no classification", f"type {doc.doc_type}", f"department {doc.department}"]
    return ", ".join(parts)


def ingest_file(path: Path, config: ClientConfig, store: ChunkStore, embedder: Embedder,
                enrichment: Enrichment | None = None, on_stage: StageCallback | None = None) -> FileResult:
    """Ingest one file, unless every store already holds this exact version of it.

    Stage order (M8): extract, classify, chunk, facts, summary, embed, store. Facts are *extracted* before
    embedding but still *written* last: Postgres's file hash means "this file is complete in both stores".
    """
    report = StageReporter(on_stage)
    try:
        return _ingest_file(path, config, store, embedder, enrichment, report)
    except Exception as exc:
        if report.current:
            report.fail(report.current, f"{type(exc).__name__}: {exc}"[:300])
        raise


def _ingest_file(path: Path, config: ClientConfig, store: ChunkStore, embedder: Embedder,
                 enrichment: Enrichment | None, report: StageReporter) -> FileResult:
    if already_stored(path, config, store, enrichment):
        report.skip(STAGES, "already stored: same file, same content")
        return FileResult(path.name, classify(path.name, config), SKIPPED)

    report.start("extract")
    raw = reader_for(path, config).extract(path)
    unreadable = f"; page(s) {_page_list(raw.unreadable_pages)} could not be read and were left out" if raw.unreadable_pages else ""
    report.done("extract", f"{len(raw.pages)} pages, {sum(len(p.text) for p in raw.pages)} characters{unreadable}")

    report.start("classify")
    doc = enrich(raw, config)
    report.done("classify", header_text(doc))

    report.start("chunk")
    chunks = get_chunker(config.doc_types[doc.doc_type], config.ingestion).chunk(doc)
    if not chunks:
        report.fail("chunk", "no text found (scanned image? needs an OCR extractor)")
        report.skip(STAGES[STAGES.index("chunk") + 1:], "not reached")
        return FileResult(doc.source, doc.doc_type, EMPTY, doc_no=doc.doc_no)
    report.done("chunk", f"{len(chunks)} passages")

    structured = config.doc_types[doc.doc_type].structured
    extraction = Extraction("", [])
    links: list[dict[str, str]] = []
    if enrichment and (structured or enrichment.graph):
        report.start("facts", f"writing the {structured.table} table" if structured else "finding the entities and links")
        done = []
        if structured:
            extraction = enrichment.extractor.extract(doc, structured)
            dropped = f"; {len(extraction.dropped)} values refused by the checks" if extraction.dropped else ""
            done.append(f"{len(extraction.rows)} {structured.table} rows{dropped}")
        if enrichment.graph:
            links, skipped = enrichment.graph.extract(doc)
            done.append(f"{len(links)} graph links" + (f" ({skipped} text window(s) skipped)" if skipped else ""))
        report.done("facts", "; ".join(done))
    else:
        report.skip(["facts"], "no fact table for this document type" if enrichment else "enrichment off")

    summary = ""
    if enrichment and enrichment.summarizer:
        report.start("summary")
        try:
            summary = enrichment.summarizer.summarise(doc)
        except ModelApiError as exc:
            if not exc.refused_content:
                raise
            summary = ""  # M12.1: the model's safety screening refused the text; the passages are still stored
        if summary:
            chunks = [*chunks, summary_chunk(doc, summary)]
        report.done("summary", f"{len(summary.split())} words" if summary else "no summary (the model returned none)")
    else:
        report.skip(["summary"], "summaries off")

    report.start("embed")
    found = embed_around_refusals(embedder, [c.text for c in chunks])  # cached + 429 retry (M1)
    refused = sum(v is None for v in found)
    chunks = [c for c, v in zip(chunks, found) if v is not None]
    vectors = [v for v in found if v is not None]
    if not chunks:
        report.fail("embed", "every passage was refused by the embedding model's safety screening")
        report.skip(["store"], "not reached")
        return FileResult(doc.source, doc.doc_type, EMPTY, doc_no=doc.doc_no)
    note = f"; {refused} passage(s) refused by the model's safety screening and left out" if refused else ""
    report.done("embed", f"{len(vectors)} vectors{note}")

    report.start("store")
    store.replace_document(doc.source, chunks, vectors)
    if enrichment:  # Postgres last: its hash means "this file is complete in both stores"
        enrichment.store.replace_document(doc, summary, structured.table if structured else None, extraction.rows,
                                          links=links)
    where = "search index and facts database" if enrichment else "search index"
    report.done("store", f"{len(chunks)} passages in the {where}")
    return FileResult(doc.source, doc.doc_type, INGESTED, len(chunks), doc.doc_no, len(extraction.rows),
                      tuple(extraction.dropped), bool(summary))


def embed_around_refusals(embedder, texts: list[str]) -> list[list[float] | None]:
    """M12.1: embed all texts; if the model's safety screening refuses a batch (HTTP 422), split it in halves until
    only the refused texts are left. Those get None (left out); one odd passage no longer fails a whole manual.
    Only the refused batch costs extra calls, and every call is cached."""
    if not texts:
        return []
    try:
        return list(embedder.embed_documents(texts))
    except ModelApiError as exc:
        if not exc.refused_content:
            raise
        if len(texts) == 1:
            return [None]
    half = len(texts) // 2
    return embed_around_refusals(embedder, texts[:half]) + embed_around_refusals(embedder, texts[half:])


def _page_list(pages: list[int], show: int = 10) -> str:
    listed = ", ".join(str(p) for p in pages[:show])
    return listed + (f" and {len(pages) - show} more" if len(pages) > show else "")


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


def remove_document(source: str, doc_no: str, store: ChunkStore, structured: StructuredStore | None = None) -> str | None:
    """Take one file out of every store, then flag the newest revision left of its document as latest.
    Returns the source that is now the latest revision (None if no revision of doc_no is left)."""
    store.delete_document(source)
    if structured:
        structured.delete_document(source)
    refresh_latest({doc_no}, store, structured)
    revisions = [Revision(r["source"], doc_no, r["date"], r["version"]) for r in store.revisions(doc_no)]
    return latest_sources(revisions).get(doc_no)


def ingest_one(path: Path, config: ClientConfig, store: ChunkStore, embedder: Embedder,
               enrichment: Enrichment | None = None, on_stage: StageCallback | None = None) -> FileResult:
    """One file (an upload, M8): ingest it, then re-check which revision of its document is the latest."""
    if enrichment:
        enrichment.store.ensure_schema()
    result = ingest_file(path, config, store, embedder, enrichment, on_stage)
    if result.status == INGESTED:
        refresh_latest({result.doc_no}, store, enrichment.store if enrichment else None)
        revisions = [Revision(r["source"], result.doc_no, r["date"], r["version"])
                     for r in store.revisions(result.doc_no)]
        is_latest = latest_sources(revisions).get(result.doc_no) == result.source
        others = len(revisions) - 1
        note = "the latest revision" if is_latest else "an older revision: a newer one is already stored"
        if others > 0:
            note += f"; {others} other revision(s) of {result.doc_no} on file"
        StageReporter(on_stage).done("store", f"{result.chunks} passages stored; {note}")
    return result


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
