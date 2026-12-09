"""M8 documents against the real databases (needs up, db-setup, ingest, and the NVIDIA key for the upload;
cached after the first run). The upload test adds SOP-QA-099 and removes it again at the end."""

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from org_intel.config.client_config import load_client_config
from org_intel.config.settings import get_settings
from org_intel.ingestion.pipeline import STAGES

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[1]
UPLOAD = "SOP-QA-099.pdf"


@pytest.fixture(scope="module")
def store():
    from org_intel.stores.postgres_store import build_postgres_store
    settings = get_settings()
    s = build_postgres_store(settings, load_client_config(settings.client_config_path))
    try:
        s.list_documents(["public"])
    except Exception as exc:  # databases down or nothing ingested
        pytest.skip(f"Postgres not available: {type(exc).__name__}: {exc}")
    return s


def test_register_hides_contracts_from_internal(store) -> None:
    internal = store.list_documents(["public", "internal"])
    confidential = store.list_documents(["public", "internal", "confidential"])
    assert internal and not [d for d in internal if d["doc_type"] == "contract"]
    assert [d for d in confidential if d["doc_type"] == "contract"]


def test_register_flags_superseded_revisions(store) -> None:
    rows = {d["source"]: d["is_latest"] for d in store.list_documents(["public", "internal"])}
    assert rows["SOP-QA-001_Rev1.pdf"] is False and rows["SOP-QA-001_Rev2.pdf"] is True


def test_fact_totals_respect_the_level(store) -> None:
    assert store.fact_totals(["public", "internal"])["contracts"]["rows"] == 0
    full = store.fact_totals(["public", "internal", "confidential"])
    assert full["contracts"]["rows"] == 8 and full["defects"]["rows"] == 55


def test_document_visible_follows_the_level(store) -> None:
    contract = next(d["source"] for d in store.list_documents(["confidential"]) if d["doc_type"] == "contract")
    assert store.document_visible(contract, ["public", "internal", "confidential"])
    assert not store.document_visible(contract, ["public", "internal"])


def _sop_pdf(path: Path) -> bytes:
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    c.setTitle("Thread Locker Application")
    lines = ["Doc No: SOP-QA-099   Rev: 1   Effective: 2026-12-01   Classification: Internal",
             "1. Purpose", "How to apply medium-strength thread locker to M8 fasteners on the HX line.",
             "2. Procedure", "Clean threads, apply two drops of thread locker, tighten within 5 minutes."]
    for i, line in enumerate(lines):
        c.drawString(72, 780 - 16 * i, line)
    c.save()
    return path.read_bytes()


def test_upload_job_register_and_file(store, tmp_path: Path) -> None:
    from org_intel.api.app import _ingest_app, app
    settings = get_settings()
    if not settings.api_key:
        pytest.skip("API_KEY not set")
    headers = {"X-API-Key": settings.api_key.get_secret_value()}
    client = TestClient(app)
    try:
        r = client.post("/documents", files={"file": (UPLOAD, _sop_pdf(tmp_path / UPLOAD), "application/pdf")},
                        headers=headers)
        assert r.status_code == 202, r.text
        job_id = r.json()["job_id"]
        for _ in range(240):  # up to 2 minutes
            job = client.get(f"/jobs/{job_id}", headers=headers).json()
            if job["status"] in ("done", "failed"):
                break
            time.sleep(0.5)
        assert job["status"] == "done", job
        stages = {s["stage"]: s for s in job["stages"]}
        assert list(stages) == list(STAGES)
        # M12.1: SOPs have no fact table, but the Facts step now finds their graph links
        assert stages["facts"]["status"] == "done" and "graph links" in stages["facts"]["detail"], stages["facts"]
        assert all(stages[s]["status"] == "done" for s in STAGES), stages
        assert stages["classify"]["detail"].startswith("Doc No SOP-QA-099, revision 1, effective 2026-12-01, internal")

        register = client.get("/documents", params={"access_level": "internal", "doc_type": "sop"}, headers=headers).json()
        assert UPLOAD in [d["source"] for d in register["documents"]]
        pdf = client.get(f"/documents/{UPLOAD}/file", params={"access_level": "internal"}, headers=headers)
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
        assert client.get(f"/documents/{UPLOAD}/file", params={"access_level": "public"}, headers=headers).status_code == 404
    finally:
        store.delete_document(UPLOAD)
        _ingest_app().store.delete_document(UPLOAD)
        (settings.upload_dir / UPLOAD).unlink(missing_ok=True)


def test_sources_without_level_finds_only_unknown_or_empty_levels(store) -> None:
    """M12.1: the startup repair asks this; every sample has a known level, so a fake row is the only hit."""
    from psycopg import sql

    from org_intel.stores.postgres_store import DOCUMENTS_TABLE

    levels = ["public", "internal", "confidential"]
    assert "NOLEVEL-TEST.pdf" not in store.sources_without_level(levels)
    with store._connect() as conn:
        conn.execute(sql.SQL("INSERT INTO {} (source, doc_no, access_level) VALUES ('NOLEVEL-TEST.pdf', 'NOLEVEL-TEST', '')")
                     .format(store._table(DOCUMENTS_TABLE)))
    try:
        assert "NOLEVEL-TEST.pdf" in store.sources_without_level(levels)
    finally:
        store.delete_document("NOLEVEL-TEST.pdf")


def test_graph_links_follow_the_access_level_and_are_removed_with_their_document(store) -> None:
    """M12.1: doc_links rows carry the document's metadata, so the reader role's rules apply to them."""
    from psycopg import sql

    from org_intel.stores.postgres_store import DOCUMENTS_TABLE, LINKS_TABLE

    store.ensure_schema()
    with store._connect() as conn:
        conn.execute(sql.SQL("INSERT INTO {} (source, doc_no, access_level, is_latest) "
                             "VALUES ('LINKS-TEST.pdf', 'LINKS-TEST', 'confidential', true)").format(store._table(DOCUMENTS_TABLE)))
    try:
        assert "LINKS-TEST.pdf" in store.sources_without_links()
        link = {"from_name": "ST-20", "from_type": "machine", "relation": "uses", "to_name": "TSC pump", "to_type": "component"}
        assert store.replace_links("LINKS-TEST.pdf", [link]) == 1
        assert "LINKS-TEST.pdf" not in store.sources_without_links()
        mine = [r for r in store.fact_rows(LINKS_TABLE, ["public", "internal", "confidential"]) if r["source"] == "LINKS-TEST.pdf"]
        assert [(r["from_name"], r["relation"], r["access_level"]) for r in mine] == [("ST-20", "uses", "confidential")]
        assert not [r for r in store.fact_rows(LINKS_TABLE, ["public", "internal"]) if r["source"] == "LINKS-TEST.pdf"]
    finally:
        store.delete_document("LINKS-TEST.pdf")
    assert not [r for r in store.fact_rows(LINKS_TABLE, ["confidential"]) if r["source"] == "LINKS-TEST.pdf"]
