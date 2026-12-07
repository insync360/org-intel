"""The Postgres fact store against the real database (needs ./dev.ps1 up).

Each test uses a throwaway schema, dropped at the end. What matters most here is safety:
row-level security, read-only transactions and the time limit are enforced by Postgres itself.
"""

import uuid
from pathlib import Path

import psycopg
import pytest

from org_intel.config.client_config import load_client_config
from org_intel.config.settings import get_settings
from org_intel.ingestion.models import Document
from org_intel.query.sql_route import SqlRoute
from org_intel.stores.postgres_store import DOCUMENTS_TABLE, PostgresStore, postgres_conninfo

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[1]
ALL = ["public", "internal", "confidential"]
INTERNAL = ["public", "internal"]


def _doc(source: str, doc_no: str, doc_type: str, access: str, version: str = "1", date: str = "2026-01-01") -> Document:
    return Document(source=source, path=Path(source), file_hash=f"hash-{source}", pages=[], title=f"Title {doc_no}",
                    doc_no=doc_no, doc_type=doc_type, department="quality", date=date, version=version,
                    is_latest=True, access_level=access)


@pytest.fixture
def store():
    settings = get_settings()
    config = load_client_config(ROOT / "config" / "client.yaml")
    s = PostgresStore(postgres_conninfo(settings), f"test_kb_{uuid.uuid4().hex[:8]}", settings.postgres_reader_role,
                      config)
    s.ensure_schema()
    s.replace_document(_doc("CTR-1.pdf", "CTR-1", "contract", "confidential"), "A contract.", "contracts",
                       [{"supplier": "Acme GmbH", "has_warranty_clause": False, "warranty_months": None}])
    s.replace_document(_doc("QC-1_r1.pdf", "QC-1", "qc_report", "internal", "1", "2026-01-28"), "Old.", "defects",
                       [{"period": "2026-01", "machine": "CNC-07", "defect_type": "porosity", "defect_count": 99}])
    s.replace_document(_doc("QC-1_r2.pdf", "QC-1", "qc_report", "internal", "2", "2026-02-02"), "New.", "defects",
                       [{"period": "2026-01", "machine": "CNC-07", "defect_type": "porosity", "defect_count": 9},
                        {"period": "2026-01", "machine": "BRAZE-02", "defect_type": "leak", "defect_count": 1}])
    s.set_latest("QC-1", "QC-1_r2.pdf")
    yield s
    s.drop()


def _run(store: PostgresStore, query: str, levels: list[str], timeout_ms: int = 5000):
    return store.run_readonly(query, levels, latest_only=True, timeout_ms=timeout_ms, max_rows=50)


def test_tables_come_from_config(store: PostgresStore) -> None:
    assert set(store.tables()) == {"defects", "contracts"}  # routable only (M8)
    assert set(store.all_tables()) == {"defects", "contracts", "components"}
    assert store.count(DOCUMENTS_TABLE) == 3
    assert store.file_hash_of("CTR-1.pdf") == "hash-CTR-1.pdf"
    assert store.file_hash_of("nope.pdf") is None


def test_row_level_security_hides_higher_access_levels(store: PostgresStore) -> None:
    assert _run(store, "SELECT supplier FROM contracts", ALL).rows == [("Acme GmbH",)]
    assert _run(store, "SELECT supplier FROM contracts", INTERNAL).rows == []
    assert store.distinct_values("contracts", "supplier", INTERNAL, True, 10) == []  # names don't leak either
    assert store.describe_sources(["CTR-1.pdf"], INTERNAL, True) == []


def test_only_latest_revision_is_visible(store: PostgresStore) -> None:
    result = _run(store, "SELECT sum(defect_count) AS total, string_agg(DISTINCT source, ', ') AS sources FROM defects", ALL)
    assert result.rows == [(10, "QC-1_r2.pdf")]
    assert result.columns == ["total", "sources"]
    everything = store.run_readonly("SELECT count(*) FROM defects", ALL, latest_only=False, timeout_ms=5000, max_rows=5)
    assert everything.rows == [(3,)]


def test_writes_are_refused_even_if_the_guard_were_bypassed(store: PostgresStore) -> None:
    with pytest.raises(psycopg.Error):
        _run(store, "INSERT INTO contracts (supplier) VALUES ('x') RETURNING supplier", ALL)
    with pytest.raises(psycopg.Error):
        _run(store, "SELECT 1 FROM contracts FOR UPDATE", ALL)
    assert store.count("contracts") == 1


def test_slow_query_is_stopped(store: PostgresStore) -> None:
    with pytest.raises(psycopg.errors.QueryCanceled):
        _run(store, "SELECT pg_sleep(3)", ALL, timeout_ms=200)


def test_row_cap(store: PostgresStore) -> None:
    result = store.run_readonly("SELECT generate_series(1, 10)", ALL, True, 5000, max_rows=3)
    assert len(result.rows) == 3 and result.truncated


def test_sql_route_end_to_end_with_a_fake_llm(store: PostgresStore) -> None:
    class FakeLLM:
        def __init__(self) -> None:
            self.prompts: list[str] = []

        def chat(self, messages, **options) -> str:
            self.prompts.append(messages[0].content)
            if len(self.prompts) == 1:
                return ('{"sql": "SELECT machine, defect_count, source AS sources FROM defects '
                        "WHERE defect_type ILIKE '%porosity%'\"}")
            return "CNC-07 recorded 9 porosity defects in January 2026."

    config = load_client_config(ROOT / "config" / "client.yaml")
    llm = FakeLLM()
    outcome = SqlRoute(llm, store, config).answer("How many porosity defects in January 2026?", INTERNAL)

    assert outcome.answer == "CNC-07 recorded 9 porosity defects in January 2026."
    assert [s["source"] for s in outcome.sources] == ["QC-1_r2.pdf"]  # the latest revision only
    assert "CNC-07" in llm.prompts[0] and "Acme" not in llm.prompts[0]  # real values, but none above the level
    assert "CNC-07 | 9 | QC-1_r2.pdf" in llm.prompts[1]
