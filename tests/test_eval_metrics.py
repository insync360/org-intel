"""Scoring functions: recall, reciprocal rank, key facts, citation hit."""

import pytest

from org_intel.evaluation.metrics import (
    citation_hit,
    mean,
    must_contain_score,
    normalise,
    recall_at_k,
    reciprocal_rank,
)

RANKED = ["a.pdf", "a.pdf", "b.pdf", "c.pdf", "d.pdf", "e.pdf"]  # one entry per chunk, best first


def test_recall_single_document() -> None:
    assert recall_at_k(RANKED, ["b.pdf"], k=5) == 1.0
    assert recall_at_k(RANKED, ["e.pdf"], k=5) == 0.0  # 6th chunk: outside the top 5


def test_recall_multi_document_question_counts_each_document() -> None:
    assert recall_at_k(RANKED, ["a.pdf", "c.pdf", "x.pdf"], k=5) == pytest.approx(2 / 3)


def test_recall_with_no_expected_documents_is_zero() -> None:
    assert recall_at_k(RANKED, [], k=5) == 0.0


def test_reciprocal_rank() -> None:
    assert reciprocal_rank(RANKED, ["a.pdf"]) == 1.0
    assert reciprocal_rank(RANKED, ["b.pdf", "d.pdf"]) == pytest.approx(1 / 3)  # first right one wins
    assert reciprocal_rank(RANKED, ["x.pdf"]) == 0.0
    assert reciprocal_rank([], ["a.pdf"]) == 0.0


def test_normalise_thousands_case_and_spaces() -> None:
    assert normalise("Every 5,000  Cycles") == "every 5000 cycles"
    assert normalise("1,234,567 parts") == "1234567 parts"
    assert normalise("3, 5, 8") == "3, 5, 8"  # a list is not a thousands separator


def test_must_contain_score() -> None:
    answer = "Calibrate every 6 months or 5000 cycles [1]."
    assert must_contain_score(answer, ["6 months", "5,000 cycles"]) == 1.0
    assert must_contain_score(answer, ["6 months", "±4%"]) == 0.5
    assert must_contain_score(answer, []) is None


def test_citation_hit() -> None:
    assert citation_hit(["x.pdf", "SOP-QA-004.pdf"], ["SOP-QA-004.pdf"])
    assert not citation_hit(["x.pdf"], ["SOP-QA-004.pdf"])
    assert not citation_hit([], ["SOP-QA-004.pdf"])


def test_mean() -> None:
    assert mean([1.0, 0.5]) == 0.75
    assert mean([]) is None
