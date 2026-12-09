"""Turn an /ask answer (JSON dict) into what the page shows. Pure functions: no Streamlit, easy to test."""

from dataclasses import dataclass
from typing import Any

ROUTE_MEANING = {
    "sql": "facts extracted into tables at ingestion (counts, totals, contract terms)",
    "summary": "the one-paragraph summaries of whole documents",
    "search": "the best-matching passages of the documents",
}

DECLINE_MEANING = {
    "unknown_id": "the question names a code that appears in no document",
    "no_candidates": "nothing you are allowed to see matches the question",
    "low_score": "no passage you are allowed to see is close enough to the question",
    "llm_not_found": "the best passages were read, but they don't contain the answer",
    "llm_no_reply": "the model ran out of room before it wrote an answer",
    "no_citation": "an answer was written but could not be traced to a source, so it is not shown",
}

FALLBACK_MEANING = {
    "no_sql": "the tables can't answer this question",
    "rejected": "the generated query was refused by the safety check",
    "db_error": "the database could not run the generated query",
    "no_rows": "the tables hold no matching rows you are allowed to see",
    "no_sources": "the query result did not say which documents it came from",
    "llm_not_found": "the rows did not answer the question",
}


@dataclass
class SqlTable:
    columns: list[str]
    rows: list[list[str]]


def route_label(answer: dict[str, Any]) -> str:
    """E.g. 'SQL (answered from facts ...)', or 'SEARCH (looked in ...)' for a decline."""
    if answer.get("declined_reason") == "unknown_id":
        return "none (stopped before routing: unknown code)"
    route = answer.get("route", "search")
    verb = "looked in" if answer.get("found") is False else "answered from"
    return f"{route.upper()} ({verb} {ROUTE_MEANING.get(route, 'an unknown route')})"


def fallback_text(answer: dict[str, Any]) -> str | None:
    """Why the router's first choice did not answer, or None when it did."""
    fallback = answer.get("debug", {}).get("fallback")
    if not fallback:
        return None
    first, _, reason = str(fallback).partition(":")
    why = FALLBACK_MEANING.get(reason, DECLINE_MEANING.get(reason, reason))
    return f"The router first tried {first.upper()}, but {why}; so normal search was used."


def decline_text(answer: dict[str, Any]) -> str | None:
    """Why the question was not answered, or None when it was."""
    if answer.get("found", True):
        return None
    reason = answer.get("declined_reason") or ""
    return f"Not found in the documents: {DECLINE_MEANING.get(reason, reason or 'no reason given')}."


def citation_label(citation: dict[str, Any]) -> str:
    """E.g. '[1] SPEC-HX-4421 Rev B, page 1 (SPEC-HX-4421_RevB.pdf)'."""
    rev = f" Rev {citation['version']}" if citation.get("version") else ""
    return f"[{citation['n']}] {citation['doc_no']}{rev}, page {citation['page']}  ({citation['source']})"


def sql_table(answer: dict[str, Any]) -> SqlTable | None:
    """The rows the SQL route read, or None when no SQL ran."""
    debug = answer.get("debug", {})
    if not debug.get("sql"):
        return None
    return SqlTable(list(debug.get("sql_columns") or []), [list(r) for r in debug.get("sql_rows") or []])


def sql_text(answer: dict[str, Any]) -> str | None:
    sql = answer.get("debug", {}).get("sql")
    return " ".join(str(sql).split()) if sql else None


def retrieved_sources(answer: dict[str, Any]) -> list[dict[str, Any]]:
    """The passages search ranked highest, with their rerank scores (empty when search didn't run)."""
    return [
        {"rank": i, "source": s.get("source"), "page": s.get("page"), "score": round(float(s.get("score", 0)), 2),
         "found_by": s.get("found_by")}
        for i, s in enumerate(answer.get("debug", {}).get("sources") or [], start=1)
    ]
