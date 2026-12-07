"""Scoring functions. Pure: lists and strings in, numbers out. No models, no databases."""

import math
import re


def recall_at_k(ranked_sources: list[str], expected: list[str], k: int) -> float:
    """Share of the expected documents that appear among the top-k results.

    `ranked_sources` is one entry per chunk, best first, so a document can appear more than once.
    """
    if not expected:
        return 0.0
    top = set(ranked_sources[:k])
    return sum(1 for doc in set(expected) if doc in top) / len(set(expected))


def reciprocal_rank(ranked_sources: list[str], expected: list[str]) -> float:
    """1 / position of the first chunk from an expected document (1st = 1.0, 2nd = 0.5 …); 0 if none."""
    for position, source in enumerate(ranked_sources, start=1):
        if source in expected:
            return 1.0 / position
    return 0.0


def normalise(text: str) -> str:
    """Lower case, thousands separators removed ("5,000" -> "5000"), runs of spaces collapsed."""
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text.lower())
    return " ".join(text.split())


def must_contain_score(answer: str, facts: list[str]) -> float | None:
    """Share of the must-have facts found in the answer. None when there are no facts to check."""
    if not facts:
        return None
    haystack = normalise(answer)
    return sum(1 for fact in facts if normalise(fact) in haystack) / len(facts)


def citation_hit(cited_sources: list[str], expected: list[str]) -> bool:
    """Does at least one citation point to a document that holds the answer?"""
    return any(source in expected for source in cited_sources)


def mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def precision_at_k(ranked_sources: list[str], expected: list[str], k: int) -> float:
    """Share of the top-k passages that come from a document holding the answer (M8).

    Recall@k asks "is the right document in there at all?"; precision@k asks "how much of what the model reads
    is useful?". Fewer than k passages: divided by how many there are.
    """
    top = ranked_sources[:k]
    if not top:
        return 0.0
    return sum(1 for source in top if source in expected) / len(top)


def percentile(values: list[float], share: float) -> float | None:
    """Nearest-rank percentile: the smallest value with at least `share` of all values at or below it."""
    if not values:
        return None
    ordered = sorted(values)
    rank = math.ceil(share * len(ordered) - 1e-9)  # e.g. p95 of 20 values: the 19th smallest
    return ordered[min(max(rank, 1), len(ordered)) - 1]
