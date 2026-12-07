"""FastAPI app: GET /health (M0), POST /ask (M4; conversation memory M8), POST /ask/stream (M8 live trace),
documents: GET/POST /documents, GET /jobs/{id}, GET /documents/{source}/file (M8);
proof and graph: GET /eval/runs, /eval/latest, /eval/compare, GET /graph (M8).

Every endpoint except /health needs the X-API-Key header (M8): they all live on `protected`, a router whose
dependency checks the key, so a new endpoint added there can't forget it. The Swagger pages are off unless
API_DOCS=true in .env.
"""

import json
import queue
import secrets
import threading
from collections.abc import Iterator
from functools import lru_cache

from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, File, Header, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.sse import EventSourceResponse, format_sse_event
from pydantic import BaseModel, Field

from org_intel.api.documents import DocumentStore, UploadRejected, build_register, check_upload, find_file
from org_intel.api.jobs import InMemoryJobStore, JobRunner
from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.evaluation.proof import ResultsFolder, compare_view, run_view
from org_intel.graph.builder import build_graph
from org_intel.config.settings import Settings, get_settings
from org_intel.ingestion.pipeline import FileResult, StageCallback
from org_intel.query.pipeline import QueryPipeline
from org_intel.query.retriever import UnknownAccessLevelError, allowed_levels
from org_intel.query.rewriter import Turn
from org_intel.query.trace import ERROR, CallbackTrace, TraceEvent
from org_intel.stores.health import HealthCheck, default_checks


def create_app(docs: bool) -> FastAPI:
    if docs:
        return FastAPI(title="org-intel")
    return FastAPI(title="org-intel", docs_url=None, redoc_url=None, openapi_url=None)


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
    # Demo only: the caller states their access level. In production it comes from SSO, never the request.
    access_level: str | None = None
    # M8: earlier turns of this chat, oldest first. Empty = a new chat. Only the last memory.history_turns are used.
    history: list[TurnIn] = Field(default=[], max_length=20)


@lru_cache
def get_pipeline() -> QueryPipeline:
    """Built once, on the first question (Milvus + NVIDIA clients). Tests replace this with a fake."""
    from org_intel.query.factory import build_query_app

    return build_query_app().pipeline


def require_api_key(
    x_api_key: str | None = Header(default=None), settings: Settings = Depends(get_settings)
) -> None:
    expected = settings.api_key.get_secret_value() if settings.api_key else ""
    if not expected:
        raise HTTPException(503, "API_KEY is not set in .env, so the API is disabled")
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(401, "Missing or wrong X-API-Key header")


# Every endpoint below needs the API key. Add new endpoints to this router, never to `app` directly.
protected = APIRouter(dependencies=[Depends(require_api_key)])


def _history(request: AskRequest) -> list[Turn]:
    return [Turn(t.question, t.answer) for t in request.history]


@protected.post("/ask")
def ask(request: AskRequest, pipeline: QueryPipeline = Depends(get_pipeline)) -> dict:
    try:
        return pipeline.ask(request.question, request.access_level, _history(request)).to_dict()
    except UnknownAccessLevelError as exc:
        raise HTTPException(422, str(exc)) from exc


@protected.post("/ask/stream")
def ask_stream(request: AskRequest, pipeline: QueryPipeline = Depends(get_pipeline)) -> EventSourceResponse:
    """The same answer as /ask, plus one server-sent event per step while it is worked out (the live trace).

    Events: understood, rewritten, routed, sql_written, guarded, rows_found, fallback, passages_found, reranked,
    then exactly one of answered / declined (carrying the full /ask answer) / error.
    """
    try:
        pipeline.levels_for(request.access_level)  # a bad level is a normal 422, before the stream opens
    except UnknownAccessLevelError as exc:
        raise HTTPException(422, str(exc)) from exc
    return EventSourceResponse(_stream(pipeline, request))


_DONE = object()


def _stream(pipeline: QueryPipeline, request: AskRequest) -> Iterator[bytes]:
    """Run the pipeline in a thread; hand each trace event to the client as soon as it happens."""
    events: queue.Queue = queue.Queue()

    def work() -> None:
        try:
            pipeline.ask(request.question, request.access_level, _history(request), trace=CallbackTrace(events.put))
        except Exception as exc:  # noqa: BLE001 - the client gets an error event instead of a cut-off stream
            events.put(TraceEvent(ERROR, {"detail": f"{type(exc).__name__}: {exc}"[:300]}, 0))
        finally:
            events.put(_DONE)

    threading.Thread(target=work, daemon=True).start()
    while (event := events.get()) is not _DONE:
        yield format_sse_event(event=event.step, data_str=json.dumps(event.to_dict(), ensure_ascii=False, default=str))




# --- M8: documents ----------------------------------------------------------------------------------

@lru_cache
def get_config() -> ClientConfig:
    return load_client_config(get_settings().client_config_path)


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
    return JobRunner(InMemoryJobStore(get_config().uploads.jobs_kept), _ingest)


def _levels(access_level: str | None, config: ClientConfig) -> list[str]:
    try:
        return allowed_levels(access_level or config.retrieval.default_access_level, config.retrieval.access_levels)
    except UnknownAccessLevelError as exc:
        raise HTTPException(422, str(exc)) from exc


@protected.get("/documents")
def list_documents(access_level: str | None = None, department: str | None = None, doc_type: str | None = None,
                   latest: bool | None = None, config: ClientConfig = Depends(get_config),
                   store: DocumentStore = Depends(get_document_store)) -> dict:
    """The document register: every revision the caller may see, plus totals (documents per type, fact rows)."""
    return build_register(store, _levels(access_level, config), department, doc_type, latest).to_dict()


@protected.post("/documents", status_code=202)
async def upload_document(file: UploadFile = File(...), config: ClientConfig = Depends(get_config),
                          settings: Settings = Depends(get_settings),
                          runner: JobRunner = Depends(get_job_runner)) -> dict:
    """Save one PDF to UPLOAD_DIR and ingest it in the background. Poll GET /jobs/{job_id} for the stages."""
    limit = int(config.uploads.max_mb * 1024 * 1024)
    content = await file.read(limit + 1)  # one byte over the limit is enough to refuse it
    try:
        check_upload(file.filename or "", content, config.uploads)
    except UploadRejected as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    path = settings.upload_dir / (file.filename or "")
    path.write_bytes(content)
    job = runner.submit(path)
    return {"job_id": job.id, "file": job.file, "status": job.status}


@protected.get("/jobs/{job_id}")
def get_job(job_id: str, runner: JobRunner = Depends(get_job_runner)) -> dict:
    job = runner.get(job_id)
    if job is None:
        raise HTTPException(404, "No such job (jobs are kept in memory: an API restart forgets them)")
    return job.to_dict()


@protected.get("/documents/{source}/file")
def document_file(source: str, access_level: str | None = Query(default=None),
                  config: ClientConfig = Depends(get_config), settings: Settings = Depends(get_settings),
                  store: DocumentStore = Depends(get_document_store)) -> FileResponse:
    """The PDF itself, shown in the browser. Add #page=N to the URL to open it at the cited page.
    404 if the file isn't stored or the caller may not see it (so nobody can probe which files exist)."""
    levels = _levels(access_level, config)
    path = find_file(source, [settings.upload_dir, settings.documents_dir])
    if path is None or not store.document_visible(source, levels):
        raise HTTPException(404, "Document not found")
    return FileResponse(path, media_type="application/pdf", filename=source, content_disposition_type="inline")



# --- M8: knowledge graph ------------------------------------------------------------------------------

@protected.get("/graph")
def graph(access_level: str | None = None, config: ClientConfig = Depends(get_config),
          store=Depends(get_document_store)) -> dict:
    """Machines -> parts -> components -> suppliers -> contracts, from the fact tables the caller may see."""
    levels, g = _levels(access_level, config), config.graph
    return build_graph(store.fact_rows(g.defects.table, levels), store.fact_rows(g.components.table, levels),
                       store.fact_rows(g.contracts.table, levels), g)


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


app.include_router(protected)  # last: every route above is registered first
