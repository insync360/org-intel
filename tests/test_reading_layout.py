"""M12.2: tables read with their layout, manuals cut at their section headings, and a reading version."""

from pathlib import Path

from org_intel.config.client_config import IngestionConfig
from org_intel.ingestion.chunkers import SectionChunker, pack_sections, Line
from org_intel.ingestion.extractors import file_sha256, tidy_layout
from org_intel.ingestion.models import Document, Page

PATTERNS = [r"^\d+(\.\d+){1,3}\.?\s+[A-Z][^.|]{2,70}$", r"^[GM]\d{2,3}(\.\d)?\s+[A-Z][a-z][^|]{3,70}$",
            r"^(?=.*[A-Z]{4})[A-Z][A-Z &/()-]{5,60}$"]


def test_a_table_row_stays_on_one_line_with_its_cells_marked() -> None:
    page = ("      SYMPTOM                 PROBABLE CAUSES                REMEDY\n\n"
            "   Display reads:          ! Insufficient Air Pressure.     ! Check Air Pressure (60psi min.)\n"
            "   Indr dn                 \" Platter face prevented        \" Check for platter clearance\n")
    lines = tidy_layout(page).splitlines()
    assert lines[1] == "Display reads: | ! Insufficient Air Pressure. | ! Check Air Pressure (60psi min.)"
    assert lines[2].startswith("Indr dn | ") and len(lines) == 3
    assert tidy_layout("3.7  SERVO OFF CODES") == "3.7  SERVO OFF CODES"  # a short gap is not a cell border


def test_a_new_reading_version_gives_the_same_file_a_new_hash() -> None:
    assert file_sha256(b"pdf") == file_sha256(b"pdf", "")
    assert file_sha256(b"pdf", "2") != file_sha256(b"pdf") and file_sha256(b"pdf", "2") == file_sha256(b"pdf", "2")


def _doc(lines: list[str]) -> Document:
    return Document(source="MFG-005.pdf", path=Path("MFG-005.pdf"), file_hash="h", pages=[Page(1, "\n".join(lines))],
                    title="Lathe manual", doc_no="MFG-005")


def _words(n: int, tag: str) -> list[str]:
    return [f"{tag} line {i} " + "word " * 8 for i in range(n)]  # about 14 tokens a line


def test_a_passage_ends_before_a_heading_once_it_is_big_enough() -> None:
    is_heading = SectionChunker(PATTERNS, 100, 20, 0.3).is_heading
    lines = [Line(1, t) for t in ["4.13 Chuck", *_words(3, "a"), "4.13.1 Clamping Force Adjustment", *_words(3, "b")]]
    windows = pack_sections(lines, is_heading, 200, 20, 30)
    assert [[lines[i].text.split()[0] for i in w] for w in windows] == [["4.13", "a", "a", "a"], ["4.13.1", "b", "b", "b"]]
    # a heading after a tiny window does not cut: small sections share a passage
    assert len(pack_sections(lines, is_heading, 200, 20, 100)) == 1


def test_a_passage_cut_mid_section_names_its_section_and_overlaps() -> None:
    chunker = SectionChunker(PATTERNS, 100, 20, 0.3)
    chunks = chunker.chunk(_doc(["G105 Servo Bar Command", *_words(12, "arg")]))
    assert len(chunks) >= 2
    assert chunks[0].text.splitlines()[1] == "G105 Servo Bar Command"
    assert chunks[1].text.splitlines()[1] == "Section: G105 Servo Bar Command"
    assert chunks[0].text.splitlines()[-1] in chunks[1].text  # overlap inside a section


def test_heading_patterns_match_manual_headings_not_code_or_prose() -> None:
    is_heading = SectionChunker(PATTERNS, 800, 80, 0.3).is_heading
    for yes in ["4.13.1   Clamping Force Adjustment Procedure", "3.7  SERVO OFF CODES", "G105 Servo Bar Command",
                "M96 Jump If No Signal", "WIPS ALARM REFERENCE"]:
        assert is_heading(yes), yes
    for no in ["G04 P64", "T101 M06", "1. Put the calibration bar into the spindle.", "0.002 (0.05 mm) limit",
               "4.13.1 Clamping Force Adjustment Procedure .  .  .  . 135", "SYMPTOM | PROBABLE CAUSES | REMEDY"]:
        assert not is_heading(no), no


def test_config_defaults_keep_the_old_reading() -> None:
    ing = IngestionConfig(header_fields={}, heading_pattern="x", default_max_tokens=800, overlap_tokens=80,
                          max_row_words=12)
    assert ing.pdf_text == "plain" and ing.reading_version == "" and ing.section_patterns == []


def test_tables_mode_reads_layout_only_where_rows_have_three_cells() -> None:
    from org_intel.ingestion.extractors import PdfExtractor, table_rows

    two_columns = "We fixed one | Plant 2 passed the audit\nlong-standing problem | with two minor findings"
    table = "Display reads: | ! Insufficient Air | ! Check Air Pressure\nIndr dn | \" Platter face | \" Check clearance"
    assert table_rows(two_columns) == 0 and table_rows(table) == 2

    class Page:
        def __init__(self, layout: str) -> None:
            self.layout = layout

        def extract_text(self, extraction_mode: str = "plain") -> str:
            return self.layout if extraction_mode == "layout" else "PLAIN"

    tables = PdfExtractor("tables", table_min_rows=2)
    assert tables._page_text(Page(table)).startswith("Display reads: |")
    assert tables._page_text(Page(two_columns)) == "PLAIN"
    assert PdfExtractor("layout")._page_text(Page(two_columns)).startswith("We fixed one |")
