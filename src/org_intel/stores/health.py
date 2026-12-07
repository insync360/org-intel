"""Health checks: one small checker per database, all sharing the same interface.

A checker never raises. If the database is down, it returns ok=False with the reason.
"""

from dataclasses import dataclass
from typing import Protocol

from org_intel.config.settings import Settings


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    detail: str


class HealthCheck(Protocol):
    name: str

    def check(self) -> CheckResult: ...


def _safe(fn) -> CheckResult:
    """Run a check; turn any exception into a failed result."""
    try:
        return CheckResult(ok=True, detail=fn())
    except Exception as exc:  # noqa: BLE001 - any failure means "down"
        return CheckResult(ok=False, detail=f"{type(exc).__name__}: {exc}")


class MilvusHealth:
    name = "milvus"

    def __init__(self, settings: Settings) -> None:
        self._s = settings

    def check(self) -> CheckResult:
        def run() -> str:
            from pymilvus import MilvusClient

            client = MilvusClient(uri=self._s.milvus_uri, timeout=self._s.health_timeout_seconds)
            try:
                return f"{len(client.list_collections())} collections"
            finally:
                client.close()

        return _safe(run)


class PostgresHealth:
    name = "postgres"

    def __init__(self, settings: Settings) -> None:
        self._s = settings

    def check(self) -> CheckResult:
        def run() -> str:
            import psycopg

            with psycopg.connect(
                host=self._s.postgres_host,
                port=self._s.postgres_port,
                dbname=self._s.postgres_db,
                user=self._s.postgres_app_user,
                password=self._s.postgres_app_password.get_secret_value(),
                connect_timeout=max(1, int(self._s.health_timeout_seconds)),
            ) as conn:
                conn.execute("SELECT 1")
            return "SELECT 1 ok"

        return _safe(run)


class Neo4jHealth:
    name = "neo4j"

    def __init__(self, settings: Settings) -> None:
        self._s = settings

    def check(self) -> CheckResult:
        def run() -> str:
            from neo4j import GraphDatabase

            auth = (self._s.neo4j_user, self._s.neo4j_password.get_secret_value())
            with GraphDatabase.driver(
                self._s.neo4j_uri,
                auth=auth,
                connection_timeout=self._s.health_timeout_seconds,
            ) as driver:
                driver.verify_connectivity()
            return "connected"

        return _safe(run)


def default_checks(settings: Settings) -> list[HealthCheck]:
    """The checkers the API uses in real life."""
    return [MilvusHealth(settings), PostgresHealth(settings), Neo4jHealth(settings)]
