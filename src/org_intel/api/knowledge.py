"""M12: an administrator manages the shared knowledge base from the Knowledge page.

- POST /admin/reset {mode: "empty" | "samples", confirm: "RESET"}: a background job with three stages:
  1. clear: drop the search index (Milvus) and the facts database (Postgres schema), then create them again empty;
  2. files: MOVE the uploaded files to data/removed/<time>/ (never deleted: an admin can put them back);
  3. samples: for "samples", ingest data/samples again (model replies come from the cache).
  Saved chats and accounts are kept: they live in another schema.
- DELETE /documents/{source}: take one file out of every store; an uploaded file is moved to data/removed/<time>/.

The real work goes through `KnowledgeOps` (a small Protocol), so tests use a fake and never touch a database.
"""

import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Protocol

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from org_intel.api.auth import require_admin
from org_intel.api.documents import count_pages
from org_intel.api.jobs import JobRunner
from org_intel.config.settings import Settings, get_settings
from org_intel.ingestion.pipeline import DONE, RUNNING, STAGE_SKIPPED, StageCallback

CLEAR, FILES, SAMPLES_STAGE = "clear", "files", "samples"
RESET_STAGES = (CLEAR, FILES, SAMPLES_STAGE)
EMPTY, SAMPLES = "empty", "samples"
CONFIRM_WORD = "RESET"


class KnowledgeOps(Protocol):
    def clear(self) -> None: ...

    def ingest_folder(self, folder: Path) -> dict[str, int]: ...

    def doc_no_of(self, source: str) -> str | None: ...

    def is_current(self, path: Path) -> bool: ...

    def remove(self, source: str, doc_no: str) -> str | None: ...

    def ingest_file(self, path: Path) -> None: ...

    def sources_without_level(self) -> list[str]: ...

    def sources_without_links(self) -> list[str]: ...

    def fill_links(self, path: Path) -> int: ...


@dataclass
class IngestAppOps:
    """The real operations, on the same ingest app the upload jobs use."""

    app_factory: Callable[[], Any]

    def clear(self) -> None:
        app = self.app_factory()
        app.store.drop()
        app.facts.drop()
        app.facts.ensure_schema()
        # an empty collection, so questions get "not found" instead of an error (one cached embedding call)
        app.store.ensure_collection(len(app.clients.embedder.embed_query("collection dimension")))

    def ingest_folder(self, folder: Path) -> dict[str, int]:
        from org_intel.ingestion.pipeline import INGESTED, ingest_folder

        app = self.app_factory()
        report = ingest_folder(folder, app.config, app.store, app.clients.embedder, app.enrichment)
        return {"documents": report.count(INGESTED), "passages": sum(f.chunks for f in report.files)}

    def doc_no_of(self, source: str) -> str | None:
        return self.app_factory().store.doc_no_of(source)

    def is_current(self, path: Path) -> bool:
        """M12.2: stored in every store, and read the current way (config ingestion.reading_version)."""
        from org_intel.ingestion.pipeline import already_stored

        app = self.app_factory()
        return already_stored(path, app.config, app.store, app.enrichment)

    def remove(self, source: str, doc_no: str) -> str | None:
        from org_intel.ingestion.pipeline import remove_document

        app = self.app_factory()
        return remove_document(source, doc_no, app.store, app.facts)

    def ingest_file(self, path: Path) -> None:
        from org_intel.ingestion.pipeline import ingest_one

        app = self.app_factory()
        ingest_one(path, app.config, app.store, app.clients.embedder, app.enrichment)

    def sources_without_level(self) -> list[str]:
        app = self.app_factory()
        return app.facts.sources_without_level(app.config.retrieval.access_levels)

    def sources_without_links(self) -> list[str]:
        app = self.app_factory()
        if app.enrichment.graph is None:  # config graph.extraction.enabled: false
            return []
        app.facts.ensure_schema()  # creates doc_links on a server that had none
        return app.facts.sources_without_links()

    def fill_links(self, path: Path) -> int:
        from org_intel.ingestion.pipeline import reader_for

        app = self.app_factory()
        links, _ = app.enrichment.graph.extract(reader_for(path, app.config).extract(path))
        return app.facts.replace_links(path.name, links)


def stamp() -> str:
    return time.strftime("%Y-%m-%d_%H%M%S")


def move_files(files: list[Path], target: Path) -> int:
    """Move files into `target` (created when needed). Returns how many moved."""
    if not files:
        return 0
    target.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.move(str(f), str(target / f.name))
    return len(files)


def reset_knowledge(mode: str, ops: KnowledgeOps, settings: Settings, on_stage: StageCallback,
                    when: str | None = None) -> dict[str, Any]:
    """The reset job. Each stage reports running -> done/skipped, like an upload."""
    on_stage(CLEAR, RUNNING, "")
    ops.clear()
    on_stage(CLEAR, DONE, "search index and facts database emptied")

    on_stage(FILES, RUNNING, "")
    target = settings.removed_dir / (when or stamp())
    uploads = sorted(p for p in settings.upload_dir.glob("*") if p.is_file()) if settings.upload_dir.is_dir() else []
    moved = move_files(uploads, target)
    on_stage(FILES, DONE, f"{moved} uploaded file(s) moved to {target.as_posix()}" if moved else "no uploaded files")

    ingested = {"documents": 0, "passages": 0}
    if mode == SAMPLES:
        on_stage(SAMPLES_STAGE, RUNNING, "")
        ingested = ops.ingest_folder(settings.documents_dir)
        on_stage(SAMPLES_STAGE, DONE, f"{ingested['documents']} sample documents, {ingested['passages']} passages")
    else:
        on_stage(SAMPLES_STAGE, STAGE_SKIPPED, "left empty: upload your own documents")
    return {"mode": mode, "moved_files": moved, "moved_to": target.as_posix() if moved else None, **ingested}


RELABEL_STAGE = "relabel"
RELABEL_NAME = "Give documents without an access level one"


def relabel_documents(ops: KnowledgeOps, settings: Settings, on_stage: StageCallback) -> dict[str, Any]:
    """M12.1: before the fix, a PDF without a "Classification:" line was stored with no access level, so the access
    rules hid it from everybody. Read each such file again (model replies come from the cache): it now gets the
    configured default level. Runs once when the API starts, and finds nothing to do after that."""
    on_stage(RELABEL_STAGE, RUNNING, "looking for documents nobody can see")
    sources = ops.sources_without_level()
    fixed, missing = [], []
    for i, source in enumerate(sources, 1):
        path = find_stored_file(source, settings)
        if path is None:
            missing.append(source)
            continue
        on_stage(RELABEL_STAGE, RUNNING, f"{i} of {len(sources)}: {source}")
        doc_no = ops.doc_no_of(source)
        if doc_no:
            ops.remove(source, doc_no)
        ops.ingest_file(path)
        fixed.append(source)
    detail = f"{len(fixed)} document(s) read again" if fixed else "nothing to fix"
    if missing:
        detail += f"; file not found for {', '.join(missing)}"
    on_stage(RELABEL_STAGE, DONE, detail)
    if sources:
        print(f"Access-level check: {detail}", flush=True)  # file names only, for ./dev.ps1 deploy logs api
    return {"fixed": fixed, "missing": missing}


GRAPH_STAGE = "graph"
GRAPH_NAME = "Build the knowledge graph for documents already stored"


def find_stored_file(source: str, settings: Settings) -> Path | None:
    return next((f / source for f in (settings.upload_dir, settings.documents_dir) if (f / source).is_file()), None)


def fill_graph(ops: KnowledgeOps, settings: Settings, on_stage: StageCallback) -> dict[str, Any]:
    """M12.1: documents stored before the graph step existed get their entities and links (the text is read from
    the file again; nothing else changes). A document that gives no links is tried again at the next start: its
    model replies come from the cache, so that costs no model calls."""
    on_stage(GRAPH_STAGE, RUNNING, "looking for documents without graph links")
    sources = ops.sources_without_links()
    filled, links, missing = 0, 0, []
    for i, source in enumerate(sources, 1):
        path = find_stored_file(source, settings)
        if path is None:
            missing.append(source)
            continue
        on_stage(GRAPH_STAGE, RUNNING, f"{i} of {len(sources)}: {source}")
        try:
            links += ops.fill_links(path)
            filled += 1
        except Exception as exc:  # noqa: BLE001 - one unreadable file must not stop the others
            print(f"Graph links for {source} failed: {type(exc).__name__}", flush=True)
    detail = f"{links} links from {filled} document(s)" if sources else "every document already has its links"
    on_stage(GRAPH_STAGE, DONE, detail)
    if sources:
        print(f"Knowledge graph: {detail}", flush=True)
    return {"documents": filled, "links": links, "missing": missing}


def unfinished_uploads(ops: KnowledgeOps, settings: Settings) -> list[Path]:
    """M12.1: files in the uploads folder that are not in the knowledge base: their reading failed, or a restart
    (a deploy) cut it off. Removed and emptied-out files are moved out of the folder, so they never come back.
    M12.2: also files stored from an older way of reading (ingestion.reading_version changed): they are read again."""
    if not settings.upload_dir.is_dir():
        return []
    files = sorted(p for p in settings.upload_dir.iterdir() if p.is_file() and not p.name.startswith("."))
    return [p for p in files if not ops.is_current(p)]


def queue_relabel(ops: KnowledgeOps, settings: Settings, runner: JobRunner) -> None:
    """Called when the API starts. Runs on the upload worker, so startup isn't slowed down and nothing overlaps:
    1. documents stored without a valid access level are read again;
    2. uploads that never finished are queued again as normal uploads (they show in the Knowledge page's list);
    3. documents without graph links get them (M12.1)."""
    def task(on_stage: StageCallback) -> dict[str, Any]:
        result = relabel_documents(ops, settings, on_stage)
        again = unfinished_uploads(ops, settings)
        for path in again:
            runner.submit(path, pages=count_pages(path))
        if again:
            print(f"Uploads queued again after a restart: {len(again)}", flush=True)
        # 3. documents stored before the graph step get their links (after the requeued uploads)
        if ops.sources_without_links():
            runner.submit_task(GRAPH_NAME, (GRAPH_STAGE,), lambda stage: fill_graph(ops, settings, stage))
        return {**result, "requeued": [p.name for p in again]}

    runner.submit_task(RELABEL_NAME, (RELABEL_STAGE,), task)


# --- routes ------------------------------------------------------------------------------------------------------

@lru_cache
def get_knowledge_ops() -> KnowledgeOps:
    from org_intel.api.app import _ingest_app  # the same cached ingest app the uploads use

    return IngestAppOps(_ingest_app)


def get_runner() -> JobRunner:
    from org_intel.api.app import get_job_runner  # the uploads' runner: one worker, so a reset never overlaps one

    return get_job_runner()


class ResetRequest(BaseModel):
    mode: Literal["empty", "samples"]
    confirm: str


router = APIRouter(dependencies=[Depends(require_admin)])


@router.post("/admin/reset", status_code=202)
def reset(body: ResetRequest, ops: KnowledgeOps = Depends(get_knowledge_ops), settings: Settings = Depends(get_settings),
          runner: JobRunner = Depends(get_runner)) -> dict:
    """Empty the knowledge base, or put the sample documents back. Poll GET /jobs/{job_id} for the stages."""
    if body.confirm != CONFIRM_WORD:
        raise HTTPException(422, f'Type {CONFIRM_WORD} to confirm.')
    name = "Empty the knowledge base" if body.mode == EMPTY else "Restore the sample documents"
    def task(on_stage: StageCallback) -> dict[str, Any]:
        result = reset_knowledge(body.mode, ops, settings, on_stage)
        runner.forget_finished_uploads()  # their documents are gone; the upload list starts clean
        return result

    job = runner.submit_task(name, RESET_STAGES, task)
    return job.to_dict()


@router.delete("/documents/{source}")
def delete_document(source: str, ops: KnowledgeOps = Depends(get_knowledge_ops),
                    settings: Settings = Depends(get_settings)) -> dict:
    """Take one file out of the knowledge base. An uploaded file is moved to data/removed, never deleted."""
    if "/" in source or "\\" in source or source in ("", ".", ".."):
        raise HTTPException(422, "Give a file name, not a path.")
    doc_no = ops.doc_no_of(source)
    if doc_no is None:
        raise HTTPException(404, f"{source} is not in the knowledge base.")
    latest = ops.remove(source, doc_no)
    upload = settings.upload_dir / source
    moved = None
    if upload.is_file() and upload.resolve().parent == settings.upload_dir.resolve():
        target = settings.removed_dir / stamp()
        move_files([upload], target)
        moved = (target / source).as_posix()
    return {"source": source, "doc_no": doc_no, "latest_now": latest, "moved_to": moved}
