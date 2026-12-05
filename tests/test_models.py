"""Tests for the OWNER WRITES data shapes in `ingestion/models.py`."""

import dataclasses
from pathlib import Path

from org_intel.ingestion.models import Chunk, Document, Page


def _doc() -> Document:
    return Document(
        source="SOP-QA-002.pdf",
        path=Path("data/samples/SOP-QA-002.pdf"),
        file_hash="a" * 64,
        pages=[Page(number=1, text="Torque Verification")],
        title="Torque Verification of Bolted Joints",
    )


def test_all_three_are_dataclasses() -> None:
    for cls in (Page, Document, Chunk):
        assert dataclasses.is_dataclass(cls), f"{cls.__name__} should be a @dataclass"


def test_page_fields() -> None:
    page = Page(number=1, text="hello")
    assert page.number == 1
    assert page.text == "hello"


def test_document_metadata_starts_empty() -> None:
    doc = _doc()
    assert doc.pages[0].number == 1
    assert (doc.doc_no, doc.doc_type, doc.department) == ("", "", "")
    assert (doc.date, doc.version, doc.access_level) == ("", "", "")
    assert doc.is_latest is True


def test_document_metadata_can_be_set() -> None:
    doc = _doc()
    doc.doc_type = "sop"
    doc.is_latest = False
    assert doc.doc_type == "sop"
    assert doc.is_latest is False


def test_chunk_has_text_position_and_full_metadata() -> None:
    names = {f.name for f in dataclasses.fields(Chunk)}
    expected = {
        "id", "text", "chunk_index", "page",
        "source", "file_hash", "doc_no", "title", "doc_type", "department",
        "date", "version", "is_latest", "access_level",
    }
    assert names == expected


def test_chunk_can_be_built() -> None:
    chunk = Chunk(
        id="abc-0", text="Step 1", chunk_index=0, page=1,
        source="SOP-QA-002.pdf", file_hash="abc", doc_no="SOP-QA-002", title="Torque",
        doc_type="sop", department="quality", date="2026-02-12", version="3",
        is_latest=True, access_level="internal",
    )
    assert chunk.page == 1
    assert chunk.department == "quality"
