"""Ingestion-time enrichment (M6): structured facts for Postgres and a short summary per document.

The LLM reads the document once, when it arrives, so questions later don't have to hope the right
chunks are in the top 5. What the LLM returns is never trusted blindly:
- values are coerced to the column type (text, int, bool, month, date), or dropped;
- every extracted name and number must appear in the document text ("grounding"), or it is dropped.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from org_intel.clients.base import ChatClient, Message
from org_intel.clients.replies import find_json_object, strip_think
from org_intel.config.client_config import EnrichmentConfig, StructuredConfig
from org_intel.ingestion.models import Document

EXTRACT_PROMPT = """You copy facts from one company document into rows of a database table.

Table "{table}": {description}
Columns:
{columns}

Rules:
- Use only what the document states. Never guess or calculate. A value the document does not state is null.
- bool: true or false. If the document has no such clause or item, the answer is false.
- int: a plain number without units or thousands separators. month: "YYYY-MM". date: "YYYY-MM-DD".
- text: copy the words exactly as written in the document.
- {rows_rule}

Reply with JSON only, for example: {{"rows": [{example}]}}

Document {source}:
{text}"""

_ROWS_RULE = {
    "one": "Return exactly one row for the whole document.",
    "many": "Return one row per line of the table. Skip total, subtotal and header lines.",
}

SUMMARY_PROMPT = """Summarise this company document in at most 5 sentences, for a search index.
Say what kind of document it is, its number, its date or period, and its main facts: numbers, names,
parts, machines, decisions and trends. Use only the document. Plain sentences, no lists, no headings.

Document {doc_no} ({title}):
{text}"""

_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"]
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_DATE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")


@dataclass
class Extraction:
    table: str
    rows: list[dict[str, Any]]
    dropped: list[str] = field(default_factory=list)  # why values were dropped (logged by the ingest script)


def document_text(doc: Document, max_chars: int) -> str:
    return "\n".join(p.text for p in doc.pages)[:max_chars]


def build_extract_prompt(cfg: StructuredConfig, source: str, text: str) -> str:
    columns = "\n".join(f"- {name} ({col.type}): {col.description}" for name, col in cfg.columns.items())
    example = "{" + ", ".join(f'"{name}": ...' for name in cfg.columns) + "}"
    return EXTRACT_PROMPT.format(table=cfg.table, description=cfg.description, columns=columns,
                                 rows_rule=_ROWS_RULE[cfg.rows], example=example, source=source, text=text)


# ---------- coercion: the LLM's value -> the column type, or None ----------

def coerce(value: Any, column_type: str) -> Any:
    if value is None:
        return None
    if column_type == "bool":
        return _to_bool(value)
    if column_type == "int":
        return _to_int(value)
    text = str(value).strip()
    if column_type == "month":
        return text if _MONTH.match(text) else None
    if column_type == "date":
        return text if _DATE.match(text) else None
    return text or None


def _to_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    word = str(value).strip().lower()
    return {"true": True, "yes": True, "false": False, "no": False}.get(word)


def _to_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    text = str(value).strip().replace(",", "")
    return int(text) if re.fullmatch(r"-?\d+", text) else None


# ---------- grounding: is the value really in the document? ----------

def squash(text: str) -> str:
    """Lower case, no whitespace at all: survives words split across PDF lines ("misal ignment")."""
    return re.sub(r"\s+", "", text).lower().replace(",", "")


def is_grounded(value: Any, column_type: str, squashed_doc: str) -> bool:
    if value is None or column_type == "bool":
        return True  # yes/no is a judgement about the text, not a copied value
    if column_type == "month":
        year, month = value.split("-")
        return value in squashed_doc or f"{_MONTHS[int(month) - 1]}{year}" in squashed_doc
    return squash(str(value)) in squashed_doc


def clean_rows(raw_rows: list[Any], cfg: StructuredConfig, doc_text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Coerce + ground every value; drop rows that end up empty. Returns (rows, reasons for drops)."""
    squashed = squash(doc_text)
    rows, dropped = [], []
    for i, raw in enumerate(raw_rows):
        if not isinstance(raw, dict):
            dropped.append(f"row {i}: not an object")
            continue
        row: dict[str, Any] = {}
        for name, col in cfg.columns.items():
            value = coerce(raw.get(name), col.type)
            if raw.get(name) is not None and value is None:
                dropped.append(f"row {i}: {name}={raw.get(name)!r} is not a valid {col.type}")
            elif not is_grounded(value, col.type, squashed):
                dropped.append(f"row {i}: {name}={value!r} not found in the document")
                value = None
            row[name] = value
        if any(v is not None for v in row.values()):
            rows.append(row)
    if cfg.rows == "one" and len(rows) > 1:
        dropped.append(f"{len(rows) - 1} extra rows (table holds one row per document)")
        rows = rows[:1]
    return rows, dropped


class StructuredExtractor:
    def __init__(self, llm: ChatClient, config: EnrichmentConfig) -> None:
        self._llm = llm
        self._config = config

    def extract(self, doc: Document, cfg: StructuredConfig) -> Extraction:
        text = document_text(doc, self._config.max_document_chars)
        prompt = build_extract_prompt(cfg, doc.source, text)
        raw = self._ask(prompt, self._config.extraction_max_tokens)
        data = find_json_object(raw)
        if _unreadable(data) and self._config.extraction_retry_max_tokens:
            # Usually the hidden reasoning used the whole budget and left no reply: once more, reasoning off
            raw = self._ask(prompt, self._config.extraction_retry_max_tokens, self._config.extraction_retry_options)
            data = find_json_object(raw)
        if _unreadable(data):
            return Extraction(cfg.table, [], [f"unreadable extraction reply: {strip_think(raw)[:200]}"])
        rows, dropped = clean_rows(data["rows"], cfg, text)
        return Extraction(cfg.table, rows, dropped)


    def _ask(self, prompt: str, max_tokens: int, options: dict | None = None) -> str:
        return self._llm.chat([Message("user", prompt)], temperature=0, max_tokens=max_tokens, **(options or {}))


def _unreadable(data: dict | None) -> bool:
    return data is None or not isinstance(data.get("rows"), list)


class Summarizer:
    def __init__(self, llm: ChatClient, config: EnrichmentConfig) -> None:
        self._llm = llm
        self._config = config

    def summarise(self, doc: Document) -> str:
        text = document_text(doc, self._config.max_document_chars)
        prompt = SUMMARY_PROMPT.format(doc_no=doc.doc_no, title=doc.title or doc.source, text=text)
        raw = self._llm.chat([Message("user", prompt)], temperature=0, max_tokens=self._config.summary_max_tokens)
        return " ".join(strip_think(raw).split())
