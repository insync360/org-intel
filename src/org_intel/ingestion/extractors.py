"""Extractors turn a file on disk into a `Document` (text per page + file hash + title).

Why an interface: today we read PDFs with pypdf. Later, NVIDIA's NeMo Retriever extractor (layout, tables,
charts, OCR) replaces it. That swap is "write one new class + add one line to the registry",
never a rewrite of the pipeline. The pipeline only ever calls `get_extractor(path).extract(path)`.
"""

import hashlib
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


def file_sha256(data: bytes) -> str:
    """Fingerprint of a file's bytes. Same bytes, same hash: used to skip unchanged files."""
    return hashlib.sha256(data).hexdigest()


class PdfExtractor(Extractor):
    """Reads a PDF with pypdf: plain text per page, no layout or image understanding."""

    def extract(self, path: Path) -> Document:
        path = Path(path)
        reader = PdfReader(path)
        pages: list[Page] = []
        unreadable: list[int] = []
        for n, page in enumerate(reader.pages, start=1):
            try:
                text = page.extract_text() or ""
            except Exception:  # noqa: BLE001 - M12.1: one bad page (e.g. pypdf's safety limits) must not lose the file
                text = ""
                unreadable.append(n)
            pages.append(Page(number=n, text=text))
        return Document(
            source=path.name,
            path=path,
            file_hash=file_sha256(path.read_bytes()),
            pages=pages,
            title=_pdf_title(reader),
            unreadable_pages=unreadable,
        )


def _pdf_title(reader: PdfReader) -> str:
    meta = reader.metadata
    return (meta.title or "") if meta else ""


# File extension (lowercase) -> extractor class. A new file type = one new line here.
_EXTRACTORS: dict[str, type[Extractor]] = {".pdf": PdfExtractor}


def get_extractor(path: Path | str) -> Extractor:
    """Return an extractor for this file, chosen by its extension (case-insensitive)."""
    cls = _EXTRACTORS.get(Path(path).suffix.lower())
    if cls is None:
        raise UnsupportedFileError(f"No extractor for {path} (supported: {', '.join(_EXTRACTORS)})")
    return cls()


def supported_extensions() -> set[str]:
    """Extensions the ingest script should pick up from a folder."""
    return set(_EXTRACTORS)
