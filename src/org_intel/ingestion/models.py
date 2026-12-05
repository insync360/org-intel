"""The data shapes that flow through ingestion: Page -> Document -> Chunk.

OWNER WRITES (M3, Round 1). Make `tests/test_models.py` pass.

Use `@dataclass` from the `dataclasses` module. Field names and types below are a contract:
the Round 2 code (metadata, chunkers, Milvus store) uses exactly these names, so don't rename them.
"""

# TODO: from dataclasses import dataclass, field
# TODO: from pathlib import Path


class Page:
    """One page of extracted text.

    TODO: turn into a dataclass with these fields:
        number: int   # page number, starting at 1 (not 0!)
        text: str     # all the text pypdf found on that page
    """


class Document:
    """One source file after extraction, plus its metadata.

    TODO: turn into a dataclass with these fields.

    Filled in by the extractor (required, no defaults):
        source: str          # file name only, e.g. "SOP-QA-002.pdf" (this is what citations show)
        path: Path           # full path to the file on disk
        file_hash: str       # SHA-256 of the file's bytes, as a hex string (64 characters)
        pages: list[Page]
        title: str           # from the PDF's metadata; "" if the PDF has none

    Filled in later by Round 2 code (give them defaults):
        doc_no: str = ""        # e.g. "SOP-QA-001", read from the page header
        doc_type: str = ""      # e.g. "sop", decided from the file name
        department: str = ""    # e.g. "quality"
        date: str = ""          # effective date, "YYYY-MM-DD"
        version: str = ""       # e.g. "2" or "B"
        is_latest: bool = True  # set to False when a newer revision of the same doc_no exists
        access_level: str = ""  # e.g. "internal", "confidential"

    Hint: a list default needs `field(default_factory=list)`, but `pages` is required, so it needs no default.
    Remember: fields without defaults must come before fields with defaults.
    """


class Chunk:
    """A small piece of a document: the unit we embed, store and cite.

    TODO: turn into a dataclass with these fields (all required, no defaults):
        id: str            # unique and stable, e.g. "<file_hash>-<chunk_index>"
        text: str          # the chunk's text (what gets embedded)
        chunk_index: int   # 0, 1, 2 ... within the document
        page: int          # the page this chunk starts on (for citations)
        # a copy of the document's metadata, so every chunk can be filtered on its own:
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
    """
