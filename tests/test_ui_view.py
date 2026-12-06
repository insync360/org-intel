"""What the page shows for an answer: pure functions over the /ask JSON."""

from org_intel.ui import view

SQL_ANSWER = {
    "question": "Which contracts give less than 24 months of warranty?", "found": True, "answer": "Six ...",
    "route": "sql", "declined_reason": None,
    "citations": [{"n": 1, "source": "CTR-2026-003.pdf", "doc_no": "CTR-2026-003", "version": "1", "page": 1,
                   "title": "Contract", "snippet": "..."}],
    "debug": {"route": "sql", "sql": "SELECT supplier,\n  source AS sources FROM contracts", "sql_columns": ["supplier", "sources"],
              "sql_rows": [["Bharat", "CTR-2026-003.pdf"]]},
}


def test_route_labels() -> None:
    assert view.route_label(SQL_ANSWER).startswith("SQL (answered from facts")
    assert view.route_label({"route": "summary"}).startswith("SUMMARY (")
    assert view.route_label({}).startswith("SEARCH (answered from")
    assert view.route_label({"found": False, "declined_reason": "low_score"}).startswith("SEARCH (looked in")
    assert view.route_label({"found": False, "declined_reason": "unknown_id"}).startswith("none (stopped before routing")


def test_fallback_text() -> None:
    assert view.fallback_text(SQL_ANSWER) is None
    text = view.fallback_text({"debug": {"fallback": "sql:no_rows"}})
    assert text and "tried SQL" in text and "no matching rows" in text
    assert "tried SUMMARY" in (view.fallback_text({"debug": {"fallback": "summary:low_score"}}) or "")


def test_decline_text() -> None:
    assert view.decline_text(SQL_ANSWER) is None
    text = view.decline_text({"found": False, "declined_reason": "unknown_id"})
    assert text and text.startswith("Not found") and "code" in text
    assert "no reason" in (view.decline_text({"found": False}) or "")


def test_citation_label_with_and_without_revision() -> None:
    c = SQL_ANSWER["citations"][0]
    assert view.citation_label(c) == "[1] CTR-2026-003 Rev 1, page 1  (CTR-2026-003.pdf)"
    assert view.citation_label({**c, "version": ""}) == "[1] CTR-2026-003, page 1  (CTR-2026-003.pdf)"


def test_sql_table_and_text() -> None:
    table = view.sql_table(SQL_ANSWER)
    assert table and table.columns == ["supplier", "sources"] and table.rows == [["Bharat", "CTR-2026-003.pdf"]]
    assert view.sql_text(SQL_ANSWER) == "SELECT supplier, source AS sources FROM contracts"


def test_empty_debug_does_not_crash() -> None:
    answer = {"question": "q", "found": False, "answer": "Not found", "citations": [], "debug": {}}
    assert view.sql_table(answer) is None
    assert view.sql_text(answer) is None
    assert view.retrieved_sources(answer) == []
    assert view.fallback_text(answer) is None


def test_retrieved_sources_are_ranked_and_rounded() -> None:
    answer = {"debug": {"sources": [{"source": "a.pdf", "page": 2, "score": -1.23456, "found_by": "hybrid"}]}}
    assert view.retrieved_sources(answer) == [{"rank": 1, "source": "a.pdf", "page": 2, "score": -1.23, "found_by": "hybrid"}]
