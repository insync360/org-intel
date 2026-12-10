"""Chunkers cut a Document into Chunks. One small class per strategy, picked per doc type in config.

- by_heading: SOPs, contracts. One chunk per numbered section ("1. Purpose", "2. Procedure").
- key_value:  specs. One chunk per data row ("Torque for tie-bolts 52 Nm"), so part facts stay precise.
- default:    everything else. A window of lines up to max_tokens, overlapping its neighbour.
- sections:   manuals (M12.2). Like default, but a passage prefers to end where a section starts ("4.13.1 ..."),
              and a passage that starts mid-section names its section on its second line.

Every chunk starts with a context line (title, doc number, revision), so a chunk read on its own
still says which document it came from. That matters for look-alike codes (HX-4421 vs HX-4412).
Token counts are estimated from words; good enough until a real tokenizer is needed.
"""

import math
import re
from dataclasses import dataclass
from typing import Callable, Protocol

from org_intel.config.client_config import DocTypeConfig, IngestionConfig
from org_intel.ingestion.models import Chunk, Document, chunk_id

TOKENS_PER_WORD = 1.3  # rough average for English technical text


@dataclass(frozen=True)
class Line:
    page: int
    text: str


@dataclass(frozen=True)
class Piece:
    """A chunk's text before metadata is attached."""

    page: int
    text: str


class Chunker(Protocol):
    def chunk(self, doc: Document) -> list[Chunk]: ...


# --- shared helpers --------------------------------------------------------------

def estimate_tokens(text: str) -> int:
    return math.ceil(len(text.split()) * TOKENS_PER_WORD)


def doc_lines(doc: Document) -> list[Line]:
    return [Line(p.number, line.strip()) for p in doc.pages for line in p.text.splitlines() if line.strip()]


def context_line(doc: Document) -> str:
    rev = f" Rev {doc.version}" if doc.version else ""
    return f"{doc.title} ({doc.doc_no}{rev})" if doc.title else f"{doc.doc_no}{rev}"


def pack_lines(lines: list[Line], max_tokens: int, overlap_tokens: int = 0) -> list[list[Line]]:
    """Group consecutive lines into windows of at most `max_tokens`.

    With overlap, each window repeats the last lines of the previous one (about `overlap_tokens`),
    so a fact split across a boundary is still whole in one chunk. A single over-long line is kept whole.
    """
    windows: list[list[Line]] = []
    current: list[Line] = []
    size = 0
    for line in lines:
        cost = estimate_tokens(line.text)
        if current and size + cost > max_tokens:
            windows.append(current)
            current = _tail(current, overlap_tokens)
            size = sum(estimate_tokens(x.text) for x in current)
        current.append(line)
        size += cost
    if current:  # always holds at least one new line, never only overlap
        windows.append(current)
    return windows


def _tail(lines: list[Line], budget: int) -> list[Line]:
    """The last lines of a window that fit in `budget` tokens (for overlap)."""
    tail: list[Line] = []
    size = 0
    for line in reversed(lines):
        size += estimate_tokens(line.text)
        if size > budget:
            break
        tail.insert(0, line)
    return tail


def split_sections(lines: list[Line], heading: re.Pattern[str]) -> list[list[Line]]:
    """Cut lines into sections; each section starts at a heading line (the first may not)."""
    sections: list[list[Line]] = []
    for line in lines:
        if heading.match(line.text) or not sections:
            sections.append([])
        sections[-1].append(line)
    return sections


def is_only_title(section: list[Line], doc: Document, heading: re.Pattern[str]) -> bool:
    """The text before the first heading is often just the title again: not worth a chunk."""
    if heading.match(section[0].text):
        return False
    joined = " ".join(" ".join(x.text for x in section).split())
    return joined == " ".join(doc.title.split())


def to_chunks(doc: Document, pieces: list[Piece]) -> list[Chunk]:
    """Attach the document's metadata to each piece. Ids are stable: same file (name and bytes), same ids."""
    return [
        Chunk(
            id=chunk_id(doc, i),
            text=piece.text,
            chunk_index=i,
            page=piece.page,
            source=doc.source,
            file_hash=doc.file_hash,
            doc_no=doc.doc_no,
            title=doc.title,
            doc_type=doc.doc_type,
            department=doc.department,
            date=doc.date,
            version=doc.version,
            is_latest=doc.is_latest,
            access_level=doc.access_level,
        )
        for i, piece in enumerate(pieces)
    ]


def _piece(doc: Document, lines: list[Line], prefix: str = "") -> Piece:
    body = "\n".join(x.text for x in lines)
    head = context_line(doc) + (f"\n{prefix}" if prefix else "")
    return Piece(page=lines[0].page, text=f"{head}\n{body}")


# --- the three strategies ----------------------------------------------------------

class ByHeadingChunker:
    """One chunk per numbered section; a section over max_tokens is split at line breaks."""

    def __init__(self, heading_pattern: str, max_tokens: int) -> None:
        self._heading = re.compile(heading_pattern)
        self._max_tokens = max_tokens

    def chunk(self, doc: Document) -> list[Chunk]:
        return to_chunks(doc, self.pieces(doc))

    def pieces(self, doc: Document) -> list[Piece]:
        out: list[Piece] = []
        for section in split_sections(doc_lines(doc), self._heading):
            if not is_only_title(section, doc, self._heading):
                out += self.section_pieces(doc, section)
        return out

    def section_pieces(self, doc: Document, section: list[Line]) -> list[Piece]:
        windows = pack_lines(section, self._max_tokens)
        heading = section[0].text if self._heading.match(section[0].text) else ""
        pieces = [_piece(doc, windows[0])]
        # later parts of a long section repeat its heading, so they still make sense alone
        pieces += [_piece(doc, w, f"{heading} (continued)" if heading else "") for w in windows[1:]]
        return pieces


class KeyValueChunker:
    """Table-like sections (every line short) become one chunk per row; other sections as by_heading."""

    def __init__(self, heading_pattern: str, max_tokens: int, max_row_words: int) -> None:
        self._sections = ByHeadingChunker(heading_pattern, max_tokens)
        self._heading = re.compile(heading_pattern)
        self._max_row_words = max_row_words

    def chunk(self, doc: Document) -> list[Chunk]:
        pieces: list[Piece] = []
        for section in split_sections(doc_lines(doc), self._heading):
            if is_only_title(section, doc, self._heading):
                continue
            rows = self._rows(section)
            if rows:
                heading = section[0].text
                pieces += [_piece(doc, [row], heading) for row in rows]
            else:
                pieces += self._sections.section_pieces(doc, section)
        return to_chunks(doc, pieces)

    def _rows(self, section: list[Line]) -> list[Line]:
        """The section's data rows, or [] if it doesn't look like a table."""
        if not self._heading.match(section[0].text):
            return []
        body = section[1:]
        if len(body) < 2 or any(len(x.text.split()) > self._max_row_words for x in body):
            return []
        return body


class DefaultChunker:
    """Overlapping windows of lines, for documents without a reliable structure."""

    def __init__(self, max_tokens: int, overlap_tokens: int) -> None:
        self._max_tokens = max_tokens
        self._overlap = min(overlap_tokens, max_tokens // 2)  # overlap must leave room to move forward

    def chunk(self, doc: Document) -> list[Chunk]:
        windows = pack_lines(doc_lines(doc), self._max_tokens, self._overlap)
        return to_chunks(doc, [_piece(doc, w) for w in windows])


def pack_sections(lines: list[Line], is_heading: Callable[[str], bool], max_tokens: int, overlap_tokens: int,
                  min_tokens: int) -> list[list[int]]:
    """M12.2: windows of line positions, at most `max_tokens` each. A section heading ends the window before it once
    the window holds `min_tokens` (small sections still share a passage), and the new window starts clean at the
    heading. Only a window cut mid-section repeats the previous window's last lines (overlap)."""
    windows: list[list[int]] = []
    current: list[int] = []
    size = 0
    for i, line in enumerate(lines):
        cost = estimate_tokens(line.text)
        heading = is_heading(line.text)
        if current and (size + cost > max_tokens or (heading and size >= min_tokens)):
            windows.append(current)
            current = [] if heading else _tail_positions(lines, current, overlap_tokens)
            size = sum(estimate_tokens(lines[j].text) for j in current)
        current.append(i)
        size += cost
    if current:
        windows.append(current)
    return windows


def _tail_positions(lines: list[Line], window: list[int], budget: int) -> list[int]:
    tail = _tail([lines[j] for j in window], budget)
    return window[len(window) - len(tail):]


class SectionChunker:
    """Overlapping windows that prefer to break at section headings (manuals, M12.2)."""

    def __init__(self, patterns: list[str], max_tokens: int, overlap_tokens: int, min_share: float) -> None:
        self._patterns = [re.compile(p) for p in patterns]
        self._max_tokens = max_tokens
        self._overlap = min(overlap_tokens, max_tokens // 2)
        self._min_tokens = int(max_tokens * min_share)

    def is_heading(self, text: str) -> bool:
        return any(p.match(text) for p in self._patterns)

    def chunk(self, doc: Document) -> list[Chunk]:
        lines = doc_lines(doc)
        section: list[str] = []  # the heading each line belongs to ("" before the first one)
        for line in lines:
            section.append(line.text if self.is_heading(line.text) else (section[-1] if section else ""))
        windows = pack_sections(lines, self.is_heading, self._max_tokens, self._overlap, self._min_tokens)
        pieces = []
        for w in windows:
            first = w[0]
            starts_at_heading = section[first] == lines[first].text and self.is_heading(lines[first].text)
            prefix = "" if starts_at_heading or not section[first] else f"Section: {section[first]}"
            pieces.append(_piece(doc, [lines[j] for j in w], prefix))
        return to_chunks(doc, pieces)


# --- factory ---------------------------------------------------------------------

ChunkerFactory = Callable[[int, IngestionConfig], Chunker]

_CHUNKERS: dict[str, ChunkerFactory] = {
    "by_heading": lambda max_tokens, ing: ByHeadingChunker(ing.heading_pattern, max_tokens),
    "key_value": lambda max_tokens, ing: KeyValueChunker(ing.heading_pattern, max_tokens, ing.max_row_words),
    "default": lambda max_tokens, ing: DefaultChunker(max_tokens, ing.overlap_tokens),
    "sections": lambda max_tokens, ing: SectionChunker(ing.section_patterns, max_tokens, ing.overlap_tokens,
                                                      ing.section_min_share),
}


class UnknownChunkerError(ValueError):
    """A doc type in config names a chunker that doesn't exist."""


def get_chunker(doc_type: DocTypeConfig, ingestion: IngestionConfig) -> Chunker:
    """Build the chunker a doc type asks for, with its max_tokens (or the default)."""
    factory = _CHUNKERS.get(doc_type.chunker)
    if factory is None:
        raise UnknownChunkerError(f"Unknown chunker '{doc_type.chunker}' (known: {', '.join(_CHUNKERS)})")
    return factory(doc_type.max_tokens or ingestion.default_max_tokens, ingestion)
