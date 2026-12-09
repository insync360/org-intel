"""M12.1: the knowledge graph for ANY document, not only the fact tables (QC reports, specs, contracts).

At ingestion the model reads text spread over the document (config `graph.extraction`: `max_chars` in windows of
`window_chars`, one call each) and lists the entities it names and how they link:

    {"from": "Haas VF-2", "from_type": "machine", "relation": "uses", "to": "TSC pump", "to_type": "component"}

Only the configured entity types are kept, names and relations are checked, duplicates merged. The rows go to the
`doc_links` table with the document's metadata, so the reader role's access rules apply to them like to any fact.
A window the model refuses (safety screening) or can't answer is skipped: the graph never fails an ingest.
"""

import math
import re
from collections.abc import Iterable
from typing import Any

from org_intel.clients.base import ChatClient, Message
from org_intel.clients.replies import find_json_object, strip_think
from org_intel.config.client_config import GraphExtractionConfig
from org_intel.ingestion.models import Document

LINK_COLUMNS = ("from_name", "from_type", "relation", "to_name", "to_type")

GRAPH_PROMPT = """From this part of a company document, list the entities it names and how they are linked.
Entity types (use only these): {types}.

Rules:
- Only NAMED entities the text states: a model number, part code, product name, company, standard number or named
  procedure (for example "Haas ST-20", "TSC pump", "ISO 9001", "SOP-QA-001"). Use the names as written.
- Never an amount, value, date or duration ("28 Nm", "12 months", "6 bar"), a step ("Step 5"), or a generic word
  ("the machine", "parts", "cracks", "operator").
- "relation" is a short verb phrase, at most 4 words, read from "from" to "to" (for example "uses", "part of",
  "made of", "supplied by", "requires", "complies with", "is checked with").
- At most {max_links} links, the most important first.

Document: {title}

Text:
{text}

Reply with JSON only: {{"links": [{{"from": "...", "from_type": "...", "relation": "...", "to": "...", "to_type": "..."}}]}}"""


def windows(doc: Document, max_chars: int, window_chars: int) -> list[str]:
    """Up to max_chars of the document's text, as evenly spaced windows (start, middle, end of a long manual)."""
    text = "\n".join(p.text for p in doc.pages if p.text.strip())
    text = " ".join(text.split())
    if not text:
        return []
    if len(text) <= max_chars:
        return [text[i:i + window_chars] for i in range(0, len(text), window_chars)]
    count = max(1, math.ceil(max_chars / window_chars))
    step = (len(text) - window_chars) / max(1, count - 1)
    return [text[round(i * step):round(i * step) + window_chars] for i in range(count)]


_UNITS = ("%", "°", "nm", "n·m", "mm", "cm", "m", "km", "in", "inch", "inches", "ft", "kg", "g", "lb", "lbs", "bar",
          "psi", "kpa", "mpa", "pa", "v", "a", "w", "kw", "hz", "rpm", "s", "sec", "seconds", "min", "minutes", "h",
          "hours", "days", "weeks", "months", "years", "pieces", "pcs", "units", "cycles", "times", "l", "ml", "°c", "°f")
_AMOUNT = re.compile(r"^[\d.,/×x-]+\s*(" + "|".join(re.escape(u) for u in _UNITS) + r")(\s|$)", re.IGNORECASE)
_ENDS_IN_AMOUNT = re.compile(r"\s[\d.,]+\s*(" + "|".join(re.escape(u) for u in _UNITS) + r")$", re.IGNORECASE)
_STEP = re.compile(r"^(step|section|chapter|page|figure|table|item)\s*\d", re.IGNORECASE)


def good_name(name: str) -> bool:
    """A named thing: has a capital letter or a digit, and is not an amount, a date, a step or a section number.
    "4140 steel" and "Haas ST-20" pass; "12 months", "28 Nm", "Step 5", "cracks" and "according to" don't."""
    if not (2 <= len(name) <= 80) or not re.search(r"[A-Z0-9]", name):
        return False
    if _STEP.match(name) or _AMOUNT.match(name) or _ENDS_IN_AMOUNT.search(name) or re.fullmatch(r"[\d\s.,%/:-]+", name):
        return False
    return True



def _name(value: Any) -> str:
    return " ".join(str(value or "").split()).strip(" .,;:")


def parse_links(raw: str, entity_types: Iterable[str], limit: int) -> list[dict[str, str]]:
    allowed = {t.lower() for t in entity_types}
    data = find_json_object(strip_think(raw)) or {}
    found = data.get("links") if isinstance(data, dict) else None
    out: list[dict[str, str]] = []
    for item in found if isinstance(found, list) else []:
        if not isinstance(item, dict):
            continue
        row = {"from_name": _name(item.get("from")), "from_type": _name(item.get("from_type")).lower(),
               "relation": _name(item.get("relation")).lower(), "to_name": _name(item.get("to")),
               "to_type": _name(item.get("to_type")).lower()}
        if row["from_type"] not in allowed or row["to_type"] not in allowed:
            continue
        if not (good_name(row["from_name"]) and good_name(row["to_name"])):
            continue
        if not (2 <= len(row["relation"]) <= 40 and len(row["relation"].split()) <= 4):
            continue
        if row["from_name"].lower() == row["to_name"].lower():
            continue
        out.append(row)
    return out[:limit]


def merge(rows: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    """The same link found in two windows is kept once (names compared without case)."""
    seen: dict[tuple[str, ...], dict[str, str]] = {}
    for r in rows:
        k = (r["from_name"].lower(), r["from_type"], r["relation"], r["to_name"].lower(), r["to_type"])
        seen.setdefault(k, r)
    return list(seen.values())


class GraphLinkExtractor:
    def __init__(self, llm: ChatClient, config: GraphExtractionConfig) -> None:
        self._llm, self._config = llm, config

    def extract(self, doc: Document) -> tuple[list[dict[str, str]], int]:
        """The document's links, and how many windows were skipped (refused or unreadable)."""
        c = self._config
        rows: list[dict[str, str]] = []
        skipped = 0
        for text in windows(doc, c.max_chars, c.window_chars):
            prompt = GRAPH_PROMPT.format(types=", ".join(c.entity_types), max_links=c.max_links,
                                         title=doc.title or doc.doc_no or doc.source, text=text)
            try:
                raw = self._llm.chat([Message("user", prompt)], temperature=0, max_tokens=c.max_tokens,
                                     **c.request_options)
            except Exception:  # noqa: BLE001 - the graph is extra: a refused or failed window is skipped
                skipped += 1
                continue
            rows += parse_links(raw, c.entity_types, c.max_links)
        return merge(rows), skipped
