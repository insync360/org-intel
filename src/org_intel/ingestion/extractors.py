"""Extractors turn a file on disk into a `Document` (text per page + file hash + title).

Why an interface: today we read PDFs with pypdf. Later, NVIDIA's NeMo Retriever extractor (layout, tables,
charts, OCR) replaces it. That swap is "write one new class + add one line to the registry",
never a rewrite of the pipeline. The pipeline only ever calls `get_extractor(path).extract(path)`.
"""

import hashlib
import re
from abc import ABC, abstractmethod
from pathlib import Path

from pypdf import PdfReader

from org_intel.ingestion.models import Document, Page


class UnsupportedFileError(ValueError):
    """Raised by `get_extractor` when no extractor handles the file's extension."""


class Extractor(ABC):
    """Contract for all extractors: a file path in, a `Document` out."""

    @abstractmethod
    def extract(self, path: Path) -> Document: ...


def file_sha256(data: bytes, reading_version: str = "") -> str:
    """Fingerprint of a file's bytes. Same bytes, same hash: used to skip unchanged files.
    M12.2: with a reading version, the same bytes read another way get another hash, so they are read again."""
    return hashlib.sha256(data + (f"|reading-{reading_version}".encode() if reading_version else b"")).hexdigest()


_GAP = re.compile(r"\S\s{4,}(?=\S)")


def table_rows(text: str) -> int:
    """M12.2: lines of tidied layout text with 3 or more cells: a table, not two columns of prose."""
    return sum(1 for line in text.splitlines() if line.count(" | ") >= 2)


def tidy_layout(text: str) -> str:
    """M12.2: pypdf's layout text keeps each line where it sits on the page, padded with spaces. Keep the lines,
    drop the padding: a wide gap (4+ spaces) between two cells becomes " | ", so a table row reads as one line."""
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            lines.append(_GAP.sub(lambda m: m.group(0)[0] + " | ", line))
    return "\n".join(lines)


class PdfExtractor(Extractor):
    """Reads a PDF with pypdf: text per page, no image understanding. M12.2: `mode` "layout" keeps table rows."""

    def __init__(self, mode: str = "plain", reading_version: str = "", table_min_rows: int = 2) -> None:
        self._mode = mode  # "plain", "layout", or "tables" (layout only on pages with a table)
        self._version = reading_version
        self._table_min_rows = table_min_rows

    def _page_text(self, page) -> str:  # noqa: ANN001 - a pypdf PageObject
        if self._mode in ("layout", "tables"):
            try:
                text = tidy_layout(page.extract_text(extraction_mode="layout"))
                if self._mode == "layout" or table_rows(text) >= self._table_min_rows:
                    return text
            except Exception:  # noqa: BLE001 - layout mode is experimental in pypdf: fall back to plain on this page
                pass
        return page.extract_text() or ""

    def extract(self, path: Path) -> Document:
        path = Path(path)
        reader = PdfReader(path)
        pages: list[Page] = []
        unreadable: list[int] = []
        for n, page in enumerate(reader.pages, start=1):
            try:
                text = self._page_text(page)
            except Exception:  # noqa: BLE001 - M12.1: one bad page (e.g. pypdf's safety limits) must not lose the file
                text = ""
                unreadable.append(n)
            pages.append(Page(number=n, text=text))
        return Document(
            source=path.name,
            path=path,
            file_hash=file_sha256(path.read_bytes(), self._version),
            pages=pages,
            title=_pdf_title(reader),
            unreadable_pages=unreadable,
        )


def _pdf_title(reader: PdfReader) -> str:
    meta = reader.metadata
    return (meta.title or "") if meta else ""


# File extension (lowercase) -> extractor class. A new file type = one new line here.
_EXTRACTORS: dict[str, type[Extractor]] = {".pdf": PdfExtractor}


def get_extractor(path: Path | str, pdf_text: str = "plain", reading_version: str = "",
                  table_min_rows: int = 2) -> Extractor:
    """Return an extractor for this file, chosen by its extension (case-insensitive).
    M12.2: `pdf_text` and `reading_version` come from config ingestion (how to read, and which reading this is)."""
    cls = _EXTRACTORS.get(Path(path).suffix.lower())
    if cls is None:
        raise UnsupportedFileError(f"No extractor for {path} (supported: {', '.join(_EXTRACTORS)})")
    return cls(pdf_text, reading_version, table_min_rows)


def supported_extensions() -> set[str]:
    """Extensions the ingest script should pick up from a folder."""
    return set(_EXTRACTORS)
