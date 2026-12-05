"""Metadata rules: classify by file name, read the header, clean text, pick the latest revision.

The last test checks detection on all 22 samples against the true metadata in manifest.yaml.
"""

from pathlib import Path

import pytest
import yaml

from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.ingestion.extractors import get_extractor
from org_intel.ingestion.metadata import (
    Revision,
    classify,
    clean_text,
    department_for,
    enrich,
    latest_sources,
    read_header,
)
from org_intel.ingestion.models import Document, Page

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "data" / "samples"
HEADER = "Doc No: SPEC-HX-4421   Rev: B   Effective: 2026-09-15   Classification: Internal"


@pytest.fixture(scope="module")
def config() -> ClientConfig:
    return load_client_config(ROOT / "config" / "client.yaml")


def _doc(text: str, source: str = "SPEC-HX-4421_RevB.pdf") -> Document:
    return Document(source=source, path=Path(source), file_hash="h", pages=[Page(1, text)], title="T")


@pytest.mark.parametrize(
    ("filename", "doc_type"),
    [
        ("SOP-QA-001_Rev2.pdf", "sop"),
        ("SPEC-HX-4421_RevB.pdf", "spec"),
        ("QC-2026-10.pdf", "qc_report"),
        ("CTR-2026-009.pdf", "contract"),
        ("sop-qa-002.pdf", "sop"),  # case doesn't matter
        ("QB-2026-Q3.pdf", "default"),  # no pattern matches
    ],
)
def test_classify_by_file_name(config: ClientConfig, filename: str, doc_type: str) -> None:
    assert classify(filename, config) == doc_type


def test_department_override_and_default(config: ClientConfig) -> None:
    assert department_for("contract", config) == "procurement"
    assert department_for("sop", config) == "quality"
    assert department_for("default", config) == "quality"


def test_read_header(config: ClientConfig) -> None:
    found = read_header(HEADER, config.ingestion.header_fields)
    assert found == {"doc_no": "SPEC-HX-4421", "version": "B", "date": "2026-09-15", "access_level": "Internal"}


def test_read_header_missing_fields_are_left_out(config: ClientConfig) -> None:
    assert read_header("no header here", config.ingestion.header_fields) == {}


def test_clean_text_drops_headers_and_footers(config: ClientConfig) -> None:
    text = f"Kestrel Thermal Components Ltd.\n{HEADER}\nPlant 2, Quality Department\nPage 1\n1. Purpose\nKeep me"
    assert clean_text(text, config.ingestion.drop_lines) == "1. Purpose\nKeep me"


def test_enrich_fills_metadata_and_cleans_pages(config: ClientConfig) -> None:
    doc = enrich(_doc(f"{HEADER}\nPage 1\n1. Technical data"), config)
    assert (doc.doc_type, doc.department, doc.doc_no) == ("spec", "quality", "SPEC-HX-4421")
    assert (doc.version, doc.date, doc.access_level) == ("B", "2026-09-15", "internal")
    assert doc.pages[0].text == "1. Technical data"


def test_enrich_without_header_uses_file_name(config: ClientConfig) -> None:
    doc = enrich(_doc("just text", source="notes.pdf"), config)
    assert doc.doc_no == "notes"
    assert doc.doc_type == "default"
    assert doc.version == ""


def test_latest_is_the_newest_date_per_doc_no() -> None:
    revisions = [
        Revision("SPEC-HX-4421_RevB.pdf", "SPEC-HX-4421", "2026-09-15", "B"),
        Revision("SPEC-HX-4421_RevA.pdf", "SPEC-HX-4421", "2025-11-03", "A"),
        Revision("SOP-QA-002.pdf", "SOP-QA-002", "2026-02-12", "3"),
    ]
    assert latest_sources(revisions) == {
        "SPEC-HX-4421": "SPEC-HX-4421_RevB.pdf",
        "SOP-QA-002": "SOP-QA-002.pdf",
    }


def test_latest_same_date_is_decided_by_version_not_order() -> None:
    a = Revision("x_1.pdf", "X", "2026-01-01", "1")
    b = Revision("x_2.pdf", "X", "2026-01-01", "2")
    assert latest_sources([a, b]) == latest_sources([b, a]) == {"X": "x_2.pdf"}


@pytest.mark.skipif(not (SAMPLES / "manifest.yaml").is_file(), reason="run ./dev.ps1 samples first")
def test_detected_metadata_matches_manifest(config: ClientConfig) -> None:
    manifest = yaml.safe_load((SAMPLES / "manifest.yaml").read_text(encoding="utf-8"))["documents"]
    docs = [enrich(get_extractor(SAMPLES / m["file"]).extract(SAMPLES / m["file"]), config) for m in manifest]

    latest = latest_sources([Revision(d.source, d.doc_no, d.date, d.version) for d in docs])
    for m, d in zip(manifest, docs):
        detected = (d.doc_type, d.department, d.doc_no, d.version, d.date, d.access_level, latest[d.doc_no] == d.source)
        truth = (m["doc_type"], m["department"], m["doc_no"], m["version"], m["date"], m["access_level"], m["is_latest"])
        assert detected == truth, m["file"]
