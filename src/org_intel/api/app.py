"""FastAPI app: GET /health (M0) and POST /ask (M4)."""

import secrets
from functools import lru_cache

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field

from org_intel.config.settings import Settings, get_settings
from org_intel.query.pipeline import QueryPipeline
from org_intel.query.retriever import UnknownAccessLevelError
from org_intel.stores.health import HealthCheck, default_checks

app = FastAPI(title="org-intel")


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

class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    # Demo only: the caller states their access level. In production it comes from SSO, never the request.
    access_level: str | None = None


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
        raise HTTPException(503, "API_KEY is not set in .env, so /ask is disabled")
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(401, "Missing or wrong X-API-Key header")


@app.post("/ask", dependencies=[Depends(require_api_key)])
def ask(request: AskRequest, pipeline: QueryPipeline = Depends(get_pipeline)) -> dict:
    try:
        return pipeline.ask(request.question, request.access_level).to_dict()
    except UnknownAccessLevelError as exc:
        raise HTTPException(422, str(exc)) from exc
