"""FastAPI app. M0 has a single endpoint: GET /health."""

from fastapi import Depends, FastAPI, Response

from org_intel.config.settings import get_settings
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
