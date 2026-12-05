"""Tests for the OWNER WRITES extractors in `ingestion/extractors.py`.

The tests make their own small PDFs in a temporary folder, so they don't need `data/samples/`.
"""

import hashlib
from pathlib import Path

import pytest
from pypdf import PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from org_intel.ingestion.extractors import (
    Extractor,
    PdfExtractor,
    UnsupportedFileError,
    get_extractor,
)
from org_intel.ingestion.models import Document


def _make_pdf(path: Path, pages: list[str], title: str | None = None) -> Path:
    """Write a simple PDF: one line of text per page."""
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    if title is not None:
        c.setTitle(title)
    for text in pages:
        c.drawString(72, 750, text)
        c.showPage()
    c.save()
    return path


@pytest.fixture
def two_page_pdf(tmp_path: Path) -> Path:
    return _make_pdf(
        tmp_path / "SOP-QA-002.pdf",
        ["1. Purpose Torque Verification", "2. Procedure Use a calibrated wrench"],
        title="Torque Verification of Bolted Joints",
    )


# --- Extractor base class ------------------------------------------------------

def test_extractor_is_abstract() -> None:
    with pytest.raises(TypeError):
        Extractor()  # an abstract class can't be created directly


def test_pdf_extractor_is_an_extractor() -> None:
    assert issubclass(PdfExtractor, Extractor)


# --- PdfExtractor ----------------------------------------------------------------

def test_returns_a_document(two_page_pdf: Path) -> None:
    assert isinstance(PdfExtractor().extract(two_page_pdf), Document)


def test_source_is_the_file_name_only(two_page_pdf: Path) -> None:
    doc = PdfExtractor().extract(two_page_pdf)
    assert doc.source == "SOP-QA-002.pdf"
    assert doc.path == two_page_pdf


def test_one_page_per_pdf_page_numbered_from_1(two_page_pdf: Path) -> None:
    doc = PdfExtractor().extract(two_page_pdf)
    assert [p.number for p in doc.pages] == [1, 2]
    assert "Torque Verification" in doc.pages[0].text
    assert "calibrated wrench" in doc.pages[1].text


def test_title_comes_from_pdf_metadata(two_page_pdf: Path) -> None:
    assert PdfExtractor().extract(two_page_pdf).title == "Torque Verification of Bolted Joints"


def test_missing_title_gives_empty_string(tmp_path: Path) -> None:
    # reportlab always writes a title ("untitled"), so build a title-less PDF with pypdf instead
    pdf = tmp_path / "plain.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    with pdf.open("wb") as f:
        writer.write(f)
    assert PdfExtractor().extract(pdf).title == ""


def test_hash_is_sha256_of_the_file_bytes(two_page_pdf: Path) -> None:
    expected = hashlib.sha256(two_page_pdf.read_bytes()).hexdigest()
    assert PdfExtractor().extract(two_page_pdf).file_hash == expected


def test_same_file_same_hash_different_file_different_hash(tmp_path: Path, two_page_pdf: Path) -> None:
    other = _make_pdf(tmp_path / "other.pdf", ["something else"])
    first = PdfExtractor().extract(two_page_pdf).file_hash
    again = PdfExtractor().extract(two_page_pdf).file_hash
    assert first == again
    assert first != PdfExtractor().extract(other).file_hash


def test_metadata_is_left_for_round_2(two_page_pdf: Path) -> None:
    doc = PdfExtractor().extract(two_page_pdf)
    assert doc.doc_type == ""
    assert doc.doc_no == ""


# --- get_extractor (the factory) -----------------------------------------------

def test_factory_picks_pdf_extractor() -> None:
    assert isinstance(get_extractor("x.pdf"), PdfExtractor)


def test_factory_ignores_case() -> None:
    assert isinstance(get_extractor(Path("REPORT.PDF")), PdfExtractor)


def test_factory_rejects_unknown_types() -> None:
    with pytest.raises(UnsupportedFileError, match="x.docx"):
        get_extractor("x.docx")
