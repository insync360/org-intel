"""FastAPI app: GET /health (M0), POST /ask (M4; conversation memory M8), POST /ask/stream (M8 live trace),
documents: GET/POST /documents, GET /jobs, GET /jobs/{id}, GET /documents/{source}/file (M8);
proof and graph: GET /eval/runs, /eval/latest, /eval/compare, GET /graph (M8).

Every endpoint except /health and POST /auth/login needs a caller (M12): a person signed in with the login cookie,
or a script with the X-API-Key header. They all live on `protected`, a router whose dependency finds the caller,
so a new endpoint added there can't forget it. The caller's role decides the access level; the page can't raise
it (api/auth.py). The Swagger pages are off unless API_DOCS=true in .env.
"""

import json
import queue
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from functools import lru_cache

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.sse import EventSourceResponse, format_sse_event
from pydantic import BaseModel, Field

from org_intel.api import auth, chats, knowledge
from org_intel.api.chats import get_chat_store, history_of, own_chat
from org_intel.chats.store import Chat, ChatStore, title_from
from org_intel.api.auth import Caller, current_caller, get_config, require_admin
from org_intel.api.documents import DocumentStore, UploadRejected, build_register, count_pages, find_file, save_upload
from org_intel.api.jobs import InMemoryJobStore, IngestTimer, JobRunner
from org_intel.config.client_config import ClientConfig
from org_intel.evaluation.proof import ResultsFolder, compare_view, run_view
from org_intel.graph.builder import build_graph
from org_intel.config.settings import Settings, get_settings
from org_intel.ingestion.pipeline import FileResult, StageCallback
from org_intel.query.pipeline import QueryPipeline
from org_intel.query.retriever import UnknownAccessLevelError, allowed_levels
from org_intel.query.rewriter import Turn
from org_intel.query.trace import ERROR, CallbackTrace, TraceEvent
from org_intel.stores.health import HealthCheck, default_checks
LINKS_TABLE = "doc_links"  # M12.1: stores/postgres_store.py (not imported here: it pulls psycopg in)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """When the API starts (not in unit tests, which never start it): repair documents stored without an access level."""
    try:
        knowledge.queue_relabel(knowledge.get_knowledge_ops(), get_settings(), get_job_runner())
    except Exception as exc:  # noqa: BLE001 - a repair must never stop the API from starting
        print(f"Could not queue the access-level check: {type(exc).__name__}: {exc}")
    yield


def create_app(docs: bool) -> FastAPI:
    if docs:
        return FastAPI(title="org-intel", lifespan=lifespan)
    return FastAPI(title="org-intel", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


def _docs_enabled() -> bool:
    try:
        return get_settings().api_docs
    except Exception:  # settings incomplete (e.g. a test without .env): keep the docs off
        return False


app = create_app(_docs_enabled())


def get_checks() -> list[HealthCheck]:
    """Which checkers /health runs. Tests replace this with fakes."""
    return default_checks(get_settings())


@app.get("/health")
def health(response: Response, checks: list[HealthCheck] = Depends(get_checks)) -> dict:
    results = {c.name: c.check() for c in checks}
    all_ok = all(r.ok for r in results.values())
    response.status_code = 200 if all_ok else 503
    return {
        "status": "ok" if all_ok else "degraded",
        "checks": {name: {"ok": r.ok, "detail": r.detail} for name, r in results.items()},
    }


# --- /ask ------------------------------------------------------------------------------

class TurnIn(BaseModel):
    """One earlier exchange: what the user asked and what the assistant answered."""

    question: str = Field(min_length=1, max_length=1000)
    answer: str = Field(max_length=4000)


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    # M12: the level comes from the caller's role. An admin may ask to view as a lower level; nobody can go higher.
    access_level: str | None = None
    # M8: earlier turns of this chat, oldest first. Empty = a new chat. Only the last memory.history_turns are used.
    # M12: ignored for signed-in people: their history is read from the saved chat (chat_id) instead.
    history: list[TurnIn] = Field(default=[], max_length=20)
    # M12: the saved chat to continue. None = a new chat, created when the first answer is complete.
    chat_id: str | None = Field(default=None, max_length=64)


@lru_cache
def get_pipeline() -> QueryPipeline:
    """Built once, on the first question (Milvus + NVIDIA clients). Tests replace this with a fake."""
    from org_intel.query.factory import build_query_app

    return build_query_app().pipeline


# Every endpoint below needs a caller (signed in, or the API key). Add new endpoints here, never to `app` directly.
protected = APIRouter(dependencies=[Depends(current_caller)])


def view_level(caller: Caller, requested: str | None, config: ClientConfig) -> str:
    """The level to work at: the caller's own, or a lower one an admin asked for. An unknown level is a 422."""
    if requested and requested not in config.retrieval.access_levels:
        raise HTTPException(422, f"Unknown access level '{requested}'")
    return caller.view_level(requested, config)


def _history(request: AskRequest) -> list[Turn]:
    return [Turn(t.question, t.answer) for t in request.history]


@protected.post("/ask")
def ask(request: AskRequest, caller: Caller = Depends(current_caller), config: ClientConfig = Depends(get_config),
        pipeline: QueryPipeline = Depends(get_pipeline)) -> dict:
    level = view_level(caller, request.access_level, config)
    try:
        return pipeline.ask(request.question, level, _history(request)).to_dict()
    except UnknownAccessLevelError as exc:
        raise HTTPException(422, str(exc)) from exc


@protected.post("/ask/stream")
def ask_stream(request: AskRequest, caller: Caller = Depends(current_caller), config: ClientConfig = Depends(get_config),
               pipeline: QueryPipeline = Depends(get_pipeline),
               chat_store: ChatStore = Depends(get_chat_store)) -> EventSourceResponse:
    """The same answer as /ask, plus one server-sent event per step while it is worked out (the live trace).

    Events: understood, rewritten, routed, sql_written, guarded, rows_found, fallback, passages_found, reranked,
    then exactly one of answered / declined (carrying the full /ask answer) / error.
    M12, signed-in people: then `saved` ({chat, message_id}) once the turn is stored. A stream the browser stops
    early is never saved.
    """
    level = view_level(caller, request.access_level, config)
    try:
        pipeline.levels_for(level)  # a bad level is a normal 422, before the stream opens
    except UnknownAccessLevelError as exc:
        raise HTTPException(422, str(exc)) from exc
    chat, history = None, _history(request)
    if caller.user is not None:
        chat = own_chat(caller, request.chat_id, chat_store) if request.chat_id else None
        history = history_of(chat_store.messages(chat.id)) if chat else []
    saver = _Saver(chat_store, caller, chat, request.question, level, config.chats.title_chars)
    return EventSourceResponse(_stream(pipeline, request.question, level, history, saver))


_DONE = object()
_FINAL = {"answered", "declined"}


def _sse(step: str, data: dict) -> bytes:
    return format_sse_event(event=step, data_str=json.dumps(data, ensure_ascii=False, default=str))


class _Saver:
    """Stores a finished turn in the person's chat (a new chat on the first answer). Scripts (API key): no-op."""

    def __init__(self, store: ChatStore, caller: Caller, chat: Chat | None, question: str, level: str,
                 title_chars: int) -> None:
        self._store, self._caller, self._chat = store, caller, chat
        self._question, self._level, self._title_chars = question, level, title_chars

    def save(self, answer: dict, events: list[dict]) -> dict | None:
        if self._caller.user is None:
            return None
        chat = self._chat or self._store.create_chat(self._caller.user.id, title_from(self._question, self._title_chars))
        message = self._store.add_message(chat.id, self._question, answer, events, self._level)
        return {"chat": chat.to_dict(), "message_id": message.id, "new_chat": self._chat is None}


def _stream(pipeline: QueryPipeline, question: str, level: str, history: list[Turn], saver: _Saver) -> Iterator[bytes]:
    """Run the pipeline in a thread; hand each trace event to the client as soon as it happens; save at the end."""
    events: queue.Queue = queue.Queue()

    def work() -> None:
        try:
            pipeline.ask(question, level, history, trace=CallbackTrace(events.put), suggest=True)
        except Exception as exc:  # noqa: BLE001 - the client gets an error event instead of a cut-off stream
            events.put(TraceEvent(ERROR, {"detail": f"{type(exc).__name__}: {exc}"[:300]}, 0))
        finally:
            events.put(_DONE)

    threading.Thread(target=work, daemon=True).start()
    sent: list[dict] = []
    answer = None
    while (event := events.get()) is not _DONE:
        data = event.to_dict()
        sent.append(data)
        if event.step in _FINAL:
            answer = data.get("answer")
        yield _sse(event.step, data)
    # Only reached when the browser read the whole stream: a stopped answer is never saved
    if answer is not None:
        try:
            saved = saver.save(answer, sent)
        except Exception as exc:  # noqa: BLE001 - the answer was shown; say it wasn't kept
            yield _sse("saved", {"step": "saved", "saved": False, "detail": f"Not saved: {type(exc).__name__}"})
            return
        if saved:
            yield _sse("saved", {"step": "saved", "saved": True, **saved})




# --- M8: documents ----------------------------------------------------------------------------------

@lru_cache
def get_document_store() -> DocumentStore:
    """Postgres, read as the reader role (row-level security). Tests replace this with a fake."""
    from org_intel.stores.postgres_store import build_postgres_store

    return build_postgres_store(get_settings(), get_config())


@lru_cache
def _ingest_app():
    from org_intel.ingestion.factory import build_ingest_app

    return build_ingest_app()


def _ingest(path: Path, on_stage: StageCallback) -> FileResult:
    """The real ingest of one uploaded file: the same code as ./dev.ps1 ingest."""
    from org_intel.ingestion.pipeline import ingest_one

    a = _ingest_app()
    return ingest_one(path, a.config, a.store, a.clients.embedder, a.enrichment, on_stage)


@lru_cache
def get_job_runner() -> JobRunner:
    u = get_config().uploads
    timer = IngestTimer(u.estimate_base_seconds, u.estimate_seconds_per_page, u.estimate_learn_from)
    return JobRunner(InMemoryJobStore(u.jobs_kept), _ingest, timer)


def _levels(caller: Caller, access_level: str | None, config: ClientConfig) -> list[str]:
    """Every level the caller may see now (their own and below, or below the level an admin views as)."""
    return allowed_levels(view_level(caller, access_level, config), config.retrieval.access_levels)


@protected.get("/documents")
def list_documents(access_level: str | None = None, department: str | None = None, doc_type: str | None = None,
                   latest: bool | None = None, caller: Caller = Depends(current_caller),
                   config: ClientConfig = Depends(get_config), store: DocumentStore = Depends(get_document_store)) -> dict:
    """The document register: every revision the caller may see, plus totals (documents per type, fact rows)."""
    return build_register(store, _levels(caller, access_level, config), department, doc_type, latest).to_dict()


@lru_cache
def get_intro_writer():
    """M12.1: None when config intro.enabled is false. Tests replace this with a fake."""
    from org_intel.query.factory import build_intro_writer

    return build_intro_writer()


@protected.get("/app/intro")
def app_intro(access_level: str | None = None, caller: Caller = Depends(current_caller),
              config: ClientConfig = Depends(get_config), store: DocumentStore = Depends(get_document_store),
              writer=Depends(get_intro_writer)) -> dict:
    """M12.1: the subtitle under the brand and the Ask page's starter questions, written from the documents this
    person may see now: they change when documents are uploaded or removed, and never name a document above the
    person's level."""
    if writer is None:  # switched off: the fixed text from config, as before
        return {"site": config.ui.site, "about": "", "questions": [q.text for q in config.ui.example_questions],
                "documents": None}
    documents = store.document_summaries(_levels(caller, access_level, config), config.intro.max_docs)
    return writer.write(documents).to_dict()


@protected.post("/documents", status_code=202, dependencies=[Depends(require_admin)])
def upload_document(file: UploadFile = File(...), config: ClientConfig = Depends(get_config),
                    settings: Settings = Depends(get_settings), runner: JobRunner = Depends(get_job_runner)) -> dict:
    """Save one PDF to UPLOAD_DIR (streamed to disk, any size) and queue its ingest. The queue lives on the server,
    so closing the page doesn't stop it: GET /jobs lists every job, GET /jobs/{job_id} follows one."""
    try:
        path = save_upload(file.filename or "", file.file, settings.upload_dir, config.uploads)
    except UploadRejected as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    job = runner.submit(path, pages=count_pages(path))
    return job.to_dict(runner.eta_of(job.id))


@protected.get("/jobs", dependencies=[Depends(require_admin)])
def list_jobs(kind: Literal["upload", "task"] | None = None, runner: JobRunner = Depends(get_job_runner)) -> dict:
    """Every job the server remembers (running, queued, and the newest finished), newest first, with time estimates."""
    return {"jobs": runner.list(kind)}


@protected.post("/jobs/{job_id}/retry", status_code=202, dependencies=[Depends(require_admin)])
def retry_job(job_id: str, settings: Settings = Depends(get_settings), runner: JobRunner = Depends(get_job_runner)) -> dict:
    """M12.1: read a failed upload again from the file the server still has (no new upload needed)."""
    job = runner.get(job_id)
    if job is None or job.kind != "upload":
        raise HTTPException(404, "No such upload (jobs are kept in memory: an API restart forgets them)")
    if job.status != "failed":
        raise HTTPException(409, "Only a failed upload can be tried again")
    path = find_file(job.file, [settings.upload_dir])
    if path is None:
        raise HTTPException(404, f"{job.file} is no longer on the server: upload it again")
    again = runner.submit(path, pages=job.pages)
    runner.forget(job_id)  # the new job replaces it in the list
    return again.to_dict(runner.eta_of(again.id))


@protected.get("/jobs/{job_id}", dependencies=[Depends(require_admin)])
def get_job(job_id: str, runner: JobRunner = Depends(get_job_runner)) -> dict:
    job = runner.get(job_id)
    if job is None:
        raise HTTPException(404, "No such job (jobs are kept in memory: an API restart forgets them)")
    return job.to_dict(runner.eta_of(job_id))


@protected.get("/documents/{source}/file")
def document_file(source: str, access_level: str | None = Query(default=None), caller: Caller = Depends(current_caller),
                  config: ClientConfig = Depends(get_config), settings: Settings = Depends(get_settings),
                  store: DocumentStore = Depends(get_document_store)) -> FileResponse:
    """The PDF itself, shown in the browser. Add #page=N to the URL to open it at the cited page.
    404 if the file isn't stored or the caller may not see it (so nobody can probe which files exist)."""
    levels = _levels(caller, access_level, config)
    path = find_file(source, [settings.upload_dir, settings.documents_dir])
    if path is None or not store.document_visible(source, levels):
        raise HTTPException(404, "Document not found")
    return FileResponse(path, media_type="application/pdf", filename=source, content_disposition_type="inline")



# --- M8: knowledge graph ------------------------------------------------------------------------------

@protected.get("/graph")
def graph(access_level: str | None = None, caller: Caller = Depends(current_caller),
          config: ClientConfig = Depends(get_config), store=Depends(get_document_store)) -> dict:
    """Machines -> parts -> components -> suppliers -> contracts, from the fact tables the caller may see, plus
    (M12.1) the entities and links the model found in any document."""
    levels, g = _levels(caller, access_level, config), config.graph
    links = store.fact_rows(LINKS_TABLE, levels) if g.extraction.enabled else []  # M12.1: any document's links
    return build_graph(store.fact_rows(g.defects.table, levels), store.fact_rows(g.components.table, levels),
                       store.fact_rows(g.contracts.table, levels), g, links)


# --- M8: proof (the committed evaluation results) -----------------------------------------------------

def get_results(config: ClientConfig = Depends(get_config)) -> ResultsFolder:
    return ResultsFolder(config.evaluation.results_dir)


def _load(results: ResultsFolder, run: str | None, label: str) -> dict:
    name = run or results.latest(label)
    payload = results.load(name) if name else None
    if payload is None:
        raise HTTPException(404, f"No evaluation run '{name or label}' in the results folder")
    return payload


@protected.get("/eval/runs")
def eval_runs(results: ResultsFolder = Depends(get_results)) -> dict:
    runs = []
    for name in results.names():
        payload = results.load(name.run) or {}
        meta, o = payload.get("meta", {}), payload.get("summary", {}).get("overall", {})
        runs.append({"run": name.run, "date": name.date, "label": name.label, "routing": meta.get("routing", "off"),
                     "memory": meta.get("memory", "on"), "cache": meta.get("cache", "on"),
                     "questions": meta.get("questions"), "correct": o.get("correct"),
                     "answerable": o.get("answerable"), "git_commit": meta.get("git_commit")})
    return {"runs": runs}


@protected.get("/eval/latest")
def eval_latest(label: str | None = None, config: ClientConfig = Depends(get_config),
                results: ResultsFolder = Depends(get_results)) -> dict:
    """The newest run with this label (default: evaluation.proof.current), with the Proof screen's metrics."""
    return run_view(_load(results, None, label or config.evaluation.proof.current))


@protected.get("/eval/compare")
def eval_compare(a: str | None = None, b: str | None = None, config: ClientConfig = Depends(get_config),
                 results: ResultsFolder = Depends(get_results)) -> dict:
    """Two runs side by side (default: the newest baseline vs the newest current run from config)."""
    proof = config.evaluation.proof
    return compare_view(_load(results, a, proof.baseline), _load(results, b, proof.current), proof.regression_upto)


# --- M9: what the showcase web app needs to know about this client ----------------------------------------

def get_model_names() -> dict[str, str]:
    """The model IDs in use, by config name (llm, llm_light, embed, rerank). Tests replace this."""
    from org_intel.config.settings import get_nvidia_settings

    n = get_nvidia_settings()
    return {"llm": n.llm_model, "llm_light": n.llm_light_model, "embed": n.embed_model, "rerank": n.rerank_model}


@protected.get("/app/config")
def app_config(config: ClientConfig = Depends(get_config),
               models: dict[str, str] = Depends(get_model_names)) -> dict:
    """Brand, roles, labels and which model does which job: the web app has no client facts of its own."""
    ui = config.ui
    return {
        "brand": ui.brand,
        "site": ui.site,
        "roles": [r.model_dump() for r in ui.roles],
        "default_role": ui.default_role or (ui.roles[0].label if ui.roles else None),
        "access_levels": config.retrieval.access_levels,
        "default_access_level": config.retrieval.default_access_level,
        "failure_type_labels": ui.failure_type_labels,
        "open_items": [i.model_dump() for i in ui.open_items],
        "example_questions": [q.model_dump() for q in ui.example_questions],
        "models": {
            "facts_summary": models[config.enrichment.model],
            "router_sql_answer": models[config.routing.model],
            "rewrite": models[config.memory.model],
            "embed": models["embed"],
            "rerank": models["rerank"],
        },
        "proof": config.evaluation.proof.model_dump(),
        "k": config.evaluation.k,
        "uploads": {"max_mb": config.uploads.max_mb, "allowed_extensions": config.uploads.allowed_extensions},
    }


app.include_router(auth.router)  # /auth/login and /auth/logout need no caller; /auth/me etc. check their own
app.include_router(auth.admin_router)
app.include_router(chats.router)
app.include_router(chats.admin_router)
app.include_router(knowledge.router)  # M12: reset, delete a document (admin)
app.include_router(protected)  # last: every route above is registered first
