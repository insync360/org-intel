"""Fill in a Document's metadata: doc type, department, header fields, cleaned text, latest revision.

All rules come from `config/client.yaml`, so a new client = a new YAML file, not new code.
"""

import fnmatch
import re
from dataclasses import dataclass

from org_intel.config.client_config import ClientConfig
from org_intel.ingestion.models import Document, Page

DEFAULT_TYPE = "default"


def classify(filename: str, config: ClientConfig) -> str:
    """Doc type = the first `match` pattern that fits the file name; otherwise "default"."""
    for name, doc_type in config.doc_types.items():
        if doc_type.match and fnmatch.fnmatch(filename.upper(), doc_type.match.upper()):
            return name
    return DEFAULT_TYPE


def department_for(doc_type: str, config: ClientConfig) -> str:
    settings = config.doc_types.get(doc_type)
    return (settings.department if settings else None) or config.department_default


def read_header(text: str, header_fields: dict[str, str]) -> dict[str, str]:
    """Apply each regex to the text; return {field: value} for the ones that matched."""
    found: dict[str, str] = {}
    for name, pattern in header_fields.items():
        match = re.search(pattern, text)
        if match:
            found[name] = match.group(1).strip()
    return found


def clean_text(text: str, drop_lines: list[str]) -> str:
    """Remove repeating header/footer lines so they don't end up in every chunk."""
    patterns = [re.compile(p) for p in drop_lines]
    kept = [line for line in text.splitlines() if not any(p.search(line.strip()) for p in patterns)]
    return "\n".join(kept).strip()


def access_level_for(found: str, config: ClientConfig) -> str:
    """M12.1: every document gets a level the access rules know; an empty one would hide it from everybody.
    No classification on page 1 -> the configured default. A word we don't know (e.g. "Restricted") -> the highest
    level, so an unknown label never makes a document more visible than its author meant."""
    levels = config.retrieval.access_levels
    value = found.strip().lower()
    if not value:
        return config.ingestion.default_access_level or config.retrieval.default_access_level
    return value if value in levels else levels[-1]


def enrich(doc: Document, config: ClientConfig) -> Document:
    """Fill the metadata fields of `doc` and strip header/footer lines from its pages."""
    first_page = doc.pages[0].text if doc.pages else ""
    header = read_header(first_page, config.ingestion.header_fields)

    doc.doc_type = classify(doc.source, config)
    doc.department = department_for(doc.doc_type, config)
    doc.doc_no = header.get("doc_no") or doc.path.stem  # no header: the file name identifies it
    doc.version = header.get("version", "")
    doc.date = header.get("date", "")
    doc.access_level = access_level_for(header.get("access_level", ""), config)
    doc.pages = [Page(p.number, clean_text(p.text, config.ingestion.drop_lines)) for p in doc.pages]
    return doc


@dataclass(frozen=True)
class Revision:
    source: str
    doc_no: str
    date: str
    version: str


def latest_sources(revisions: list[Revision]) -> dict[str, str]:
    """For each doc_no, the source file of its newest revision.

    Newest = latest effective date (dates compare reliably; "Rev 2" vs "Rev B" don't).
    Same date: the higher version string wins, so the result never depends on file order.
    """
    best: dict[str, Revision] = {}
    for rev in revisions:
        current = best.get(rev.doc_no)
        if current is None or (rev.date, rev.version) > (current.date, current.version):
            best[rev.doc_no] = rev
    return {doc_no: rev.source for doc_no, rev in best.items()}
