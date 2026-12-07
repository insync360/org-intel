"""M10: the production stack's files keep their safety promises (no Docker needed to run these)."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]
CADDYFILE = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")


def test_only_caddy_publishes_ports() -> None:
    published = {name for name, s in SERVICES.items() if s.get("ports")}
    assert published == {"caddy"}
    assert all(p.split(":")[-1].split("/")[0] in ("80", "443") for p in SERVICES["caddy"]["ports"])


@pytest.mark.parametrize("name", sorted(SERVICES))
def test_every_service_restarts_and_has_a_memory_limit(name: str) -> None:
    service = SERVICES[name]
    assert service.get("restart") == "unless-stopped"
    assert service.get("mem_limit"), f"{name} has no mem_limit"


def _gigabytes(limit: str) -> float:
    number, unit = re.fullmatch(r"(\d+)([mg])", limit).groups()
    return int(number) / (1024 if unit == "m" else 1)


def test_memory_limits_fit_a_16_gb_server() -> None:
    assert sum(_gigabytes(s["mem_limit"]) for s in SERVICES.values()) <= 12  # leaves room for the OS and builds


def test_uploads_cache_and_results_survive_restarts() -> None:
    volumes = SERVICES["api"]["volumes"]
    assert "./data:/app/data" in volumes  # data/uploads, data/cache, data/samples
    assert "./eval/results:/app/eval/results" in volumes
    for name in ("postgres", "milvus", "neo4j", "milvus-etcd", "caddy"):
        assert any(":/" in v and not v.startswith(".") for v in SERVICES[name]["volumes"]), name


def test_the_app_talks_to_the_databases_inside_docker() -> None:
    env = SERVICES["api"]["environment"]
    assert env["MILVUS_URI"] == "http://milvus:19530"
    assert env["POSTGRES_HOST"] == "postgres" and env["NEO4J_URI"] == "bolt://neo4j:7687"
    assert SERVICES["streamlit"]["environment"]["API_URL"] == "http://api:8000"


def test_no_literal_secrets_in_the_compose_file() -> None:
    for name, service in SERVICES.items():
        for key, value in (service.get("environment") or {}).items():
            if re.search(r"KEY|PASSWORD|HASH|AUTH", key):
                assert "${" in str(value), f"{name}.{key} must come from .env"


def test_caddy_leaves_the_login_to_the_app_and_never_adds_the_key() -> None:
    """M12: people sign in inside the app. Caddy passes /api through, drops any X-API-Key the browser sends,
    and lets /classic through only for signed-in people (forward_auth asks the API)."""
    assert "basic_auth" not in CADDYFILE
    assert "{$API_KEY}" not in CADDYFILE
    assert "header_up -X-API-Key" in CADDYFILE
    assert "reverse_proxy api:8000" in CADDYFILE and "reverse_proxy streamlit:8501" in CADDYFILE
    classic = CADDYFILE[CADDYFILE.index("handle /classic"):]
    assert classic.index("forward_auth api:8000") < classic.index("reverse_proxy streamlit:8501")
    assert "uri /auth/check" in classic


def test_the_login_cookie_is_https_only_on_the_server() -> None:
    assert SERVICES["api"]["environment"]["SESSION_COOKIE_SECURE"] == "true"


def test_docker_builds_never_see_env_files_or_data() -> None:
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    assert {".env", ".env.*", "data", "web/node_modules"} <= set(ignored)


def test_new_setting_names_are_documented() -> None:
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for name in ("SITE_HOST", "LOGIN_OWNER_USER", "LOGIN_OWNER_HASH", "LOGIN_TESTER_USER", "LOGIN_TESTER_HASH",
                 "SESSION_COOKIE_SECURE", "DEPLOY_HOST", "DEPLOY_USER", "DEPLOY_KEY_PATH", "DEPLOY_DIR"):
        assert re.search(rf"^{name}=", example, re.M), name
