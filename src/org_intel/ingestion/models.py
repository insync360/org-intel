"""The data shapes that flow through ingestion: Page -> Document -> Chunk.

Field names are a contract: metadata, chunkers and the Milvus store all use exactly these names.
"""

import hashlib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Page:
    """One page of extracted text."""

    number: int  # page number, starting at 1 (not 0!)
    text: str  # all the text the extractor found on that page


@dataclass
class Document:
    """One source file after extraction, plus its metadata."""

    # Filled in by the extractor
    source: str  # file name only, e.g. "SOP-QA-002.pdf" (this is what citations show)
    path: Path  # full path to the file on disk
    file_hash: str  # SHA-256 of the file's bytes (64 hex characters)
    pages: list[Page]
    title: str  # from the file's metadata; "" if it has none
    unreadable_pages: list[int] = field(default_factory=list)  # M12.1: pages the extractor had to leave empty

    # Filled in later by ingestion (metadata.py). Defaults must come after the required fields.
    doc_no: str = ""  # e.g. "SOP-QA-001", read from the page header
    doc_type: str = ""  # e.g. "sop", decided from the file name
    department: str = ""  # e.g. "quality"
    date: str = ""  # effective date, "YYYY-MM-DD"
    version: str = ""  # e.g. "2" or "B"
    is_latest: bool = True  # False when a newer revision of the same doc_no exists
    access_level: str = ""  # e.g. "internal", "confidential"


@dataclass
class Chunk:
    """A small piece of a document: the unit we embed, store and cite."""

    id: str  # unique and stable: "<file_hash>-<chunk_index>"
    text: str  # the chunk's text (what gets embedded)
    chunk_index: int  # 0, 1, 2 ... within the document
    page: int  # the page this chunk starts on (for citations)
    # A copy of the document's metadata, so every chunk can be filtered on its own
    source: str
    file_hash: str
    doc_no: str
    title: str
    doc_type: str
    department: str
    date: str
    version: str
    is_latest: bool
    access_level: str


def chunk_id(doc: Document, part: int | str) -> str:
    """A passage's id: stable for the same file, and different for two files with the same bytes (a copy saved
    under another name must never share ids with the original, or removing one would remove the other's passages)."""
    file_key = hashlib.sha256(f"{doc.source}|{doc.file_hash}".encode("utf-8")).hexdigest()[:32]
    return f"{file_key}-{part}"
