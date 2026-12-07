"""FastAPI app: GET /health (M0) and POST /ask (M4, conversation memory in M8).

Every endpoint except /health needs the X-API-Key header (M8): they all live on `protected`, a router whose
dependency checks the key, so a new endpoint added there can't forget it. The Swagger pages are off unless
API_DOCS=true in .env.
"""

import secrets
from functools import lru_cache

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field

from org_intel.config.settings import Settings, get_settings
from org_intel.query.pipeline import QueryPipeline
from org_intel.query.retriever import UnknownAccessLevelError
from org_intel.query.rewriter import Turn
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


@protected.post("/ask")
def ask(request: AskRequest, pipeline: QueryPipeline = Depends(get_pipeline)) -> dict:
    history = [Turn(t.question, t.answer) for t in request.history]
    try:
        return pipeline.ask(request.question, request.access_level, history).to_dict()
    except UnknownAccessLevelError as exc:
        raise HTTPException(422, str(exc)) from exc


app.include_router(protected)
