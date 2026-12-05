"""Extractors turn a file on disk into a `Document` (text per page + file hash + title).

OWNER WRITES (M3, Round 1). Make `tests/test_extractors.py` pass.

Why an interface: today we read PDFs with pypdf. Later, NVIDIA's NeMo Retriever extractor (layout, tables,
charts, OCR) replaces it. That swap must be "write one new class + add one line to the registry",
never a rewrite of the pipeline. The pipeline will only ever call `get_extractor(path).extract(path)`.
"""

from pathlib import Path

from org_intel.ingestion.models import Document  # noqa: F401  (you'll use it in the return types)

# TODO: import hashlib, and `from abc import ABC, abstractmethod`, and `from pypdf import PdfReader`


class UnsupportedFileError(ValueError):
    """Raised by `get_extractor` when no extractor handles the file's extension."""


class Extractor:
    """Base class for all extractors.

    TODO:
    - Make this an abstract base class (inherit from ABC).
    - Declare one abstract method:  extract(self, path: Path) -> Document
      ("abstract" = subclasses must implement it; `Extractor()` itself can't be created).
    """


class PdfExtractor(Extractor):
    """Reads a PDF with pypdf.

    TODO: implement `extract(self, path: Path) -> Document`:
    1. Read the file's bytes once; file_hash = SHA-256 hex digest of those bytes (hashlib.sha256(...).hexdigest()).
    2. Open the PDF with PdfReader. For each page, page.extract_text() gives the text (it can return None: use "").
       Build a Page per PDF page, numbered from 1.
    3. title: reader.metadata.title if the PDF has metadata and a title, else "".
    4. Return a Document with source = the file name only (path.name), path, file_hash, pages, title.
    Keep it small: a helper function for the hash is a good idea.
    """

    def extract(self, path: Path):  # TODO: add the return type
        raise NotImplementedError("OWNER WRITES: PdfExtractor.extract")


# TODO: a registry dict that maps a lowercase file extension to an extractor class, e.g. {".pdf": PdfExtractor}


def get_extractor(path: Path | str) -> Extractor:
    """Return an extractor for this file, chosen by its extension.

    TODO:
    - Look up Path(path).suffix in the registry. Make it case-insensitive: "REPORT.PDF" works too.
    - Return a new instance of the class you found.
    - Unknown extension: raise UnsupportedFileError with a message that names the file.
    """
    raise NotImplementedError("OWNER WRITES: get_extractor")
