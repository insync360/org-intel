"""Chunkers: by heading, key-value rows, overlapping default windows, and the factory."""

from pathlib import Path

import pytest

from org_intel.config.client_config import DocTypeConfig, load_client_config
from org_intel.ingestion.chunkers import (
    ByHeadingChunker,
    DefaultChunker,
    KeyValueChunker,
    UnknownChunkerError,
    estimate_tokens,
    get_chunker,
)
from org_intel.ingestion.models import Document, Page, chunk_id

ROOT = Path(__file__).resolve().parents[1]
HEADING = r"^\d+\.\s+\S"

SOP_TEXT = """Torque Verification
1. Purpose
Make sure every joint is tightened correctly.
2. Procedure
Step 1: Look up the torque value.
Step 2: Use a calibrated wrench."""

SPEC_TEXT = """Specification HX-4421 Plate Heat Exchanger
1. Technical data
Part code HX-4421
Torque for tie-bolts 52 Nm
Gasket GK-118 (EPDM)
2. Change from Rev A
Tie-bolt torque raised from 45 Nm to 52 Nm because of field reports of gasket weeping under thermal cycling."""


def _doc(pages: list[str], title: str = "Torque Verification", doc_type: str = "sop") -> Document:
    return Document(
        source="SOP-QA-002.pdf", path=Path("SOP-QA-002.pdf"), file_hash="abc",
        pages=[Page(i, t) for i, t in enumerate(pages, start=1)], title=title,
        doc_no="SOP-QA-002", doc_type=doc_type, department="quality", date="2026-02-12",
        version="3", access_level="internal",
    )


# --- by_heading ---------------------------------------------------------------------

def test_by_heading_one_chunk_per_section_and_title_only_preamble_dropped() -> None:
    chunks = ByHeadingChunker(HEADING, max_tokens=800).chunk(_doc([SOP_TEXT]))
    assert len(chunks) == 2
    assert "1. Purpose" in chunks[0].text and "Step 1" not in chunks[0].text
    assert "2. Procedure" in chunks[1].text and "Step 2" in chunks[1].text


def test_every_chunk_starts_with_its_document() -> None:
    chunk = ByHeadingChunker(HEADING, 800).chunk(_doc([SOP_TEXT]))[0]
    assert chunk.text.splitlines()[0] == "Torque Verification (SOP-QA-002 Rev 3)"


def test_chunks_carry_full_metadata_and_stable_ids() -> None:
    doc = _doc([SOP_TEXT])
    chunks = ByHeadingChunker(HEADING, 800).chunk(doc)
    assert [c.id for c in chunks] == [chunk_id(doc, 0), chunk_id(doc, 1)]
    assert [c.id for c in ByHeadingChunker(HEADING, 800).chunk(_doc([SOP_TEXT]))] == [c.id for c in chunks]  # stable
    assert [c.chunk_index for c in chunks] == [0, 1]
    c = chunks[1]
    assert (c.source, c.doc_no, c.doc_type, c.department) == ("SOP-QA-002.pdf", "SOP-QA-002", "sop", "quality")
    assert (c.date, c.version, c.is_latest, c.access_level) == ("2026-02-12", "3", True, "internal")


def test_section_keeps_the_page_it_starts_on() -> None:
    doc = _doc(["1. Purpose\nFirst page text", "2. Procedure\nSecond page text"])
    assert [c.page for c in ByHeadingChunker(HEADING, 800).chunk(doc)] == [1, 2]


def test_long_section_is_split_and_later_parts_repeat_the_heading() -> None:
    steps = "\n".join(f"Step {i}: tighten bolt number {i} in a cross pattern" for i in range(1, 41))
    chunks = ByHeadingChunker(HEADING, max_tokens=100).chunk(_doc([f"2. Procedure\n{steps}"]))
    assert len(chunks) > 1
    assert all(estimate_tokens(c.text) <= 100 + 20 for c in chunks)  # + the context lines
    assert "2. Procedure (continued)" in chunks[1].text
    joined = "\n".join(c.text for c in chunks)
    assert all(f"Step {i}:" in joined for i in range(1, 41))  # nothing lost


# --- key_value --------------------------------------------------------------------

def test_key_value_table_rows_become_single_chunks() -> None:
    doc = _doc([SPEC_TEXT], title="Specification HX-4421 Plate Heat Exchanger", doc_type="spec")
    chunks = KeyValueChunker(HEADING, max_tokens=800, max_row_words=10).chunk(doc)
    rows = [c.text.splitlines() for c in chunks[:3]]
    assert rows[1] == [
        "Specification HX-4421 Plate Heat Exchanger (SOP-QA-002 Rev 3)",
        "1. Technical data",
        "Torque for tie-bolts 52 Nm",
    ]
    assert len(chunks) == 4  # 3 rows + the prose section as one chunk
    assert "weeping" in chunks[3].text


# --- default --------------------------------------------------------------------------

def test_default_short_document_is_one_chunk() -> None:
    assert len(DefaultChunker(max_tokens=800, overlap_tokens=80).chunk(_doc([SOP_TEXT]))) == 1


def test_default_windows_overlap() -> None:
    lines = "\n".join(f"Line {i} has some words in it" for i in range(1, 61))
    chunks = DefaultChunker(max_tokens=100, overlap_tokens=20).chunk(_doc([lines]))
    assert len(chunks) > 2
    first_body = chunks[0].text.splitlines()[1:]
    second_body = chunks[1].text.splitlines()[1:]
    overlap = [line for line in second_body if line in first_body]
    assert overlap and overlap == first_body[-len(overlap):]  # 2nd window starts with the 1st one's tail
    assert second_body[: len(overlap)] == overlap
    joined = "\n".join(c.text for c in chunks)
    assert all(f"Line {i} " in joined for i in range(1, 61))


def test_empty_document_gives_no_chunks() -> None:
    assert DefaultChunker(800, 80).chunk(_doc([""])) == []
    assert ByHeadingChunker(HEADING, 800).chunk(_doc(["  \n "])) == []


# --- factory -----------------------------------------------------------------------------

def test_factory_builds_the_configured_chunker() -> None:
    cfg = load_client_config(ROOT / "config" / "client.yaml")
    assert isinstance(get_chunker(cfg.doc_types["sop"], cfg.ingestion), ByHeadingChunker)
    assert isinstance(get_chunker(cfg.doc_types["spec"], cfg.ingestion), KeyValueChunker)
    assert isinstance(get_chunker(cfg.doc_types["qc_report"], cfg.ingestion), DefaultChunker)


def test_factory_rejects_unknown_chunker() -> None:
    cfg = load_client_config(ROOT / "config" / "client.yaml")
    with pytest.raises(UnknownChunkerError, match="by_magic"):
        get_chunker(DocTypeConfig(chunker="by_magic"), cfg.ingestion)
