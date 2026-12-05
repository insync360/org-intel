"""Answer one question: IDs -> retrieve -> rerank -> decline check -> LLM answer -> citation check.

All parts come in as parameters (small Protocols), so unit tests run with fakes and any part can be
swapped (another reranker, a self-hosted LLM) without touching this file.
"""

from dataclasses import asdict, dataclass, field
from typing import Any

from org_intel.clients.base import Reranker
from org_intel.config.client_config import ClientConfig
from org_intel.query.answerer import Answerer
from org_intel.query.ids import find_ids
from org_intel.query.retriever import Candidate, Retriever, allowed_levels

NOT_FOUND_MESSAGE = "Not found in the documents."

# Why a question was declined
UNKNOWN_ID = "unknown_id"  # the question names a code that appears in no document
NO_CANDIDATES = "no_candidates"  # nothing the user may see matched at all
LOW_SCORE = "low_score"  # best rerank score below decline_threshold
LLM_NOT_FOUND = "llm_not_found"  # the LLM read the sources and found no answer
NO_CITATION = "no_citation"  # the LLM answered but cited nothing valid: not trusted


@dataclass
class Citation:
    n: int
    source: str
    doc_no: str
    version: str
    page: int
    title: str
    snippet: str


@dataclass
class Answer:
    question: str
    found: bool
    answer: str
    citations: list[Citation] = field(default_factory=list)
    declined_reason: str | None = None
    debug: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _citation(n: int, c: Candidate, snippet_chars: int = 200) -> Citation:
    body = c.text.split("\n", 1)[-1]  # drop the context line the chunker added
    return Citation(n, c.source, c.doc_no, c.version, c.page, c.title, body[:snippet_chars])


class QueryPipeline:
    def __init__(self, retriever: Retriever, reranker: Reranker, answerer: Answerer, config: ClientConfig) -> None:
        self._retriever = retriever
        self._reranker = reranker
        self._answerer = answerer
        self._config = config

    def ask(self, question: str, access_level: str | None = None) -> Answer:
        level = access_level or self._config.retrieval.default_access_level
        allowed_levels(level, self._config.retrieval.access_levels)  # unknown level: fail before any work
        debug: dict[str, Any] = {"access_level": level}

        codes = find_ids(question, self._config.retrieval.id_patterns)
        unknown = self._retriever.unknown_ids(codes)
        debug.update(ids=codes, unknown_ids=unknown)
        if codes and len(unknown) == len(codes):
            return self._decline(question, UNKNOWN_ID, debug)

        candidates = self._retriever.retrieve(question, [c for c in codes if c not in unknown], level)
        debug["candidates"] = len(candidates)
        if not candidates:
            return self._decline(question, NO_CANDIDATES, debug)

        top = self.rerank(question, candidates)
        debug["top_rerank_score"] = top[0].rerank_score
        debug["sources"] = [{"source": c.source, "page": c.page, "score": c.rerank_score, "found_by": c.found_by} for c in top]
        if top[0].rerank_score < self._config.retrieval.decline_threshold:
            return self._decline(question, LOW_SCORE, debug)

        parsed = self._answerer.answer(question, top)
        if parsed.invalid:
            debug["invalid_citations"] = parsed.invalid
        if parsed.not_found:
            return self._decline(question, LLM_NOT_FOUND, debug)
        if not parsed.cited:
            debug["uncited_answer"] = parsed.text
            return self._decline(question, NO_CITATION, debug)

        citations = [_citation(n, top[n - 1]) for n in parsed.cited]
        return Answer(question, True, parsed.text, citations, debug=debug)

    def rerank(self, question: str, candidates: list[Candidate]) -> list[Candidate]:
        """Score every candidate against the question; return the best top_n, best first."""
        limit = self._config.answer.max_chunk_chars
        results = self._reranker.rerank(question, [c.text[:limit] for c in candidates])
        for r in results:
            candidates[r.index].rerank_score = r.score
        ranked = sorted(results, key=lambda r: r.score, reverse=True)
        return [candidates[r.index] for r in ranked[: self._config.retrieval.top_n]]

    @staticmethod
    def _decline(question: str, reason: str, debug: dict[str, Any]) -> Answer:
        return Answer(question, False, NOT_FOUND_MESSAGE, declined_reason=reason, debug=debug)
