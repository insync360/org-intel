"""Answer one question: IDs -> route -> (SQL | summaries | search) -> answer with citations, or decline.

Search: retrieve -> rerank -> decline check -> LLM answer -> citation check (M4).
M6 adds a router in front: counting / trend / "which ... have no ..." questions try SQL over the facts
extracted at ingestion, theme questions try the document summaries. Both fall back to search when they
can't answer, so the router can add answers but never remove one.

All parts come in as parameters (small Protocols), so unit tests run with fakes and any part can be
swapped (another reranker, a self-hosted LLM) without touching this file.
"""

from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from org_intel.clients.base import Reranker
from org_intel.config.client_config import ClientConfig
from org_intel.query.answerer import Answerer, source_blocks
from org_intel.query.ids import find_ids
from org_intel.query.retriever import Candidate, Retriever, allowed_levels
from org_intel.query.rewriter import QuestionRewriter, Turn
from org_intel.query.router import CHAT, SEARCH, SQL, SUMMARY
from org_intel.query.sql_route import SqlOutcome, format_rows
from org_intel.query.trace import (ANSWERED, DECLINED, FALLBACK, PASSAGES_FOUND, RERANKED, REWRITTEN, ROUTED,
                                   SUGGESTED, UNDERSTOOD, NoTrace, TraceListener)

NOT_FOUND_MESSAGE = "Not found in the documents."

# Why a question was declined
UNKNOWN_ID = "unknown_id"  # the question names a code that appears in no document
NO_CANDIDATES = "no_candidates"  # nothing the user may see matched at all
LOW_SCORE = "low_score"  # best rerank score below decline_threshold
LLM_NOT_FOUND = "llm_not_found"  # the LLM read the sources and found no answer
LLM_NO_REPLY = "llm_no_reply"  # M12.1: the LLM gave no answer text at all (out of room), even after the retry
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
    route: str = SEARCH  # which route produced the answer (or the decline): sql | summary | search | chat
    rewritten_question: str | None = None  # M8: the standalone question a follow-up became; None for a new chat
    # M8: the exact text the model answered from (numbered passages, or the SQL rows). Used by the faithfulness
    # judge; left out of to_dict, so the API response doesn't grow.
    evidence: list[str] = field(default_factory=list, repr=False)
    # M12: on a decline, the closest passages anyway (scored above retrieval.related_threshold), so the person can
    # judge for themselves. Never used to write the answer.
    related: list[Citation] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("evidence")
        return data


@dataclass
class Found:
    """What retrieval found for a question (before reranking)."""

    codes: list[str]  # codes in the question
    unknown: list[str]  # codes that appear in no document
    candidates: list[Candidate]  # in retrieval order: hybrid hits first, then exact-code hits

    @property
    def only_unknown_codes(self) -> bool:
        return bool(self.codes) and len(self.unknown) == len(self.codes)


def _citation(n: int, c: Candidate, snippet_chars: int = 200) -> Citation:
    body = c.text.split("\n", 1)[-1]  # drop the context line the chunker added
    return Citation(n, c.source, c.doc_no, c.version, c.page, c.title, body[:snippet_chars])


def _sql_evidence(outcome: SqlOutcome) -> list[str]:
    """What the SQL answer step saw: the query (its WHERE clause says what the rows are about) and the rows."""
    if outcome.result is None:
        return []
    return [f"Database query:\n{outcome.sql}\n\nQuery result:\n{format_rows(outcome.result)}"]


def _sql_citations(outcome: SqlOutcome, snippet_chars: int = 200) -> list[Citation]:
    """One citation per document the SQL rows came from; the snippet shows that document's rows."""
    result = outcome.result
    citations = []
    for n, src in enumerate(outcome.sources, 1):
        rows = [r for r in result.rows if src["source"] in str(dict(zip(result.columns, r)).get("sources", ""))]
        snippet = "; ".join(", ".join(f"{c}={v}" for c, v in zip(result.columns, r) if c != "sources") for r in rows)
        citations.append(Citation(n, src["source"], src["doc_no"], src["version"], 1, src["title"],
                                  (snippet or src["summary"])[:snippet_chars]))
    return citations


class QuestionRouter(Protocol):
    def route(self, question: str) -> str: ...


class SqlAnswerer(Protocol):
    def answer(self, question: str, levels: list[str], trace: TraceListener | None = None) -> SqlOutcome: ...


class ChatReply(Protocol):
    def reply(self, question: str, history: list[Turn], levels: list[str]) -> str | None: ...


class FollowUps(Protocol):
    def suggest(self, question: str, answer: str, evidence: list[str]) -> list[str]: ...


class QueryPipeline:
    def __init__(self, retriever: Retriever, reranker: Reranker, answerer: Answerer, config: ClientConfig,
                 router: QuestionRouter | None = None, sql_route: SqlAnswerer | None = None,
                 rewriter: QuestionRewriter | None = None, chat: ChatReply | None = None,
                 suggester: FollowUps | None = None) -> None:
        self._retriever = retriever
        self._reranker = reranker
        self._answerer = answerer
        self._config = config
        self._router = router  # None, or routing.enabled false: every question goes to search (M5 behaviour)
        self._sql = sql_route
        self._rewriter = rewriter  # None: history is ignored (no conversation memory)
        self._chat = chat  # M12: None = the router's "chat" route falls back to search
        self._suggester = suggester  # M12: None = no suggested follow-ups

    @property
    def routing_on(self) -> bool:
        return self._router is not None and self._config.routing.enabled

    def levels_for(self, access_level: str | None) -> tuple[str, list[str]]:
        """(level, levels it may see). Raises UnknownAccessLevelError, so callers can check before any work."""
        level = access_level or self._config.retrieval.default_access_level
        return level, allowed_levels(level, self._config.retrieval.access_levels)

    def ask(self, question: str, access_level: str | None = None, history: list[Turn] | None = None,
            trace: TraceListener | None = None, suggest: bool = False) -> Answer:
        """`history`: earlier turns of the conversation (M8). Empty or None = a new chat: no rewrite call.
        `trace`: optional listener told about every step as it happens (M8, /ask/stream).
        `suggest`: after the answer, emit SUGGESTED with follow-up questions (M12; the chat page asks for them)."""
        trace = trace or NoTrace()
        level, levels = self.levels_for(access_level)  # unknown level: fail before any work
        trace.emit(UNDERSTOOD, question=question, access_level=level, levels=levels,
                   follow_up=bool(history and self._rewriter is not None))
        debug: dict[str, Any] = {"access_level": level}
        typed = question
        rewritten = None
        if history and self._rewriter is not None:
            rewrite = self._rewriter.rewrite(question, history)
            rewritten = question = rewrite.question
            debug["rewrite"] = rewrite.status
            trace.emit(REWRITTEN, typed=typed, question=question, status=rewrite.status)
        answer = self._ask(question, levels, level, debug, trace, history or [])
        answer.question, answer.rewritten_question = typed, rewritten
        final = answer.to_dict()
        if answer.found:
            trace.emit(ANSWERED, route=answer.route, answer=final)
        else:
            trace.emit(DECLINED, route=answer.route, reason=answer.declined_reason, answer=final)
        if suggest and answer.found and answer.evidence and self._suggester is not None:
            questions = self._suggester.suggest(question, answer.answer, answer.evidence)
            if questions:
                trace.emit(SUGGESTED, questions=questions)
        return answer

    def _ask(self, question: str, levels: list[str], level: str, debug: dict[str, Any],
             trace: TraceListener, history: list[Turn] | None = None) -> Answer:
        """Today's steps (M4-M6) on a question that stands on its own."""
        codes = find_ids(question, self._config.retrieval.id_patterns)
        unknown = self._retriever.unknown_ids(codes)
        debug.update(ids=codes, unknown_ids=unknown)
        if codes and len(unknown) == len(codes):
            return self._decline(question, UNKNOWN_ID, debug)  # before routing: no route to draw

        route = self._router.route(question) if self.routing_on else SEARCH
        debug["route"] = route
        if route == CHAT and codes:
            route = debug["route"] = SEARCH  # a question naming a part or document code is never small talk
        trace.emit(ROUTED, route=route, routing_on=self.routing_on, codes=codes, unknown_codes=unknown)
        if route == CHAT:
            reply = self._chat.reply(question, history or [], levels) if self._chat is not None else None
            if reply:
                return Answer(question, True, reply, debug=debug, route=CHAT)
            debug["fallback"] = "chat:needs_search"
            trace.emit(FALLBACK, from_route=CHAT, reason="needs_search", to_route=SEARCH)
        elif route == SQL and self._sql is not None:
            outcome = self._sql.answer(question, levels, trace)
            debug.update(outcome.debug())
            if outcome.answer:
                return Answer(question, True, outcome.answer, _sql_citations(outcome), debug=debug, route=SQL,
                              evidence=_sql_evidence(outcome))
            debug["fallback"] = f"sql:{outcome.reason}"
            trace.emit(FALLBACK, from_route=SQL, reason=outcome.reason, to_route=SEARCH)
        elif route == SUMMARY:
            limit = self._config.routing.summary_top_k
            answer = self._answer(question, self._retriever.retrieve_summaries(question, level, limit), debug, trace,
                                  kind="summaries")
            if answer.found:
                answer.route = SUMMARY
                return answer
            debug["fallback"] = f"summary:{answer.declined_reason}"
            trace.emit(FALLBACK, from_route=SUMMARY, reason=answer.declined_reason, to_route=SEARCH)

        known = [c for c in codes if c not in unknown]
        return self._answer(question, self._retriever.retrieve(question, known, level), debug, trace)

    def _answer(self, question: str, candidates: list[Candidate], debug: dict[str, Any],
                trace: TraceListener | None = None, kind: str = "chunks") -> Answer:
        """Rerank candidates, check the score, let the LLM answer from the best ones, check its citations."""
        trace = trace or NoTrace()
        debug["candidates"] = len(candidates)
        by: dict[str, int] = {}
        for c in candidates:
            by[c.found_by] = by.get(c.found_by, 0) + 1
        trace.emit(PASSAGES_FOUND, count=len(candidates), found_by=by, kind=kind)
        if not candidates:
            return self._decline(question, NO_CANDIDATES, debug)

        top = self.rerank(question, candidates)
        threshold = self._config.retrieval.decline_threshold
        debug["top_rerank_score"] = top[0].rerank_score
        debug["sources"] = [{"source": c.source, "page": c.page, "score": c.rerank_score, "found_by": c.found_by} for c in top]
        trace.emit(RERANKED, top=debug["sources"], best_score=top[0].rerank_score, threshold=threshold,
                   passed=top[0].rerank_score >= threshold)
        if top[0].rerank_score < threshold:
            return self._with_related(self._decline(question, LOW_SCORE, debug), top)

        top = self._with_neighbours(top)  # M12.1: the passages around each hit go to the LLM with it
        parsed = self._answerer.answer(question, top)
        if parsed.invalid:
            debug["invalid_citations"] = parsed.invalid
        if parsed.not_found:
            reason = LLM_NO_REPLY if parsed.empty else LLM_NOT_FOUND
            return self._with_related(self._decline(question, reason, debug), top)
        if not parsed.cited:
            debug["uncited_answer"] = parsed.text
            return self._with_related(self._decline(question, NO_CITATION, debug), top)

        citations = [_citation(n, top[n - 1]) for n in parsed.cited]
        evidence = source_blocks(top, self._config.answer.max_chunk_chars)
        return Answer(question, True, parsed.text, citations, debug=debug, evidence=evidence)

    def _with_neighbours(self, top: list[Candidate]) -> list[Candidate]:
        n = self._config.retrieval.neighbours
        expand = getattr(self._retriever, "expand", None)
        return expand(top, n) if n and expand else top

    def find_candidates(self, question: str, access_level: str) -> "Found":
        """Steps 1–3: codes in the question, then retrieval (skipped when every code is unknown)."""
        codes = find_ids(question, self._config.retrieval.id_patterns)
        unknown = self._retriever.unknown_ids(codes)
        if codes and len(unknown) == len(codes):
            return Found(codes, unknown, [])
        known = [c for c in codes if c not in unknown]
        return Found(codes, unknown, self._retriever.retrieve(question, known, access_level))

    def rerank_all(self, question: str, candidates: list[Candidate]) -> list[Candidate]:
        """Score every candidate against the question; return all of them, best first."""
        if not candidates:
            return []
        limit = self._config.answer.max_chunk_chars
        results = self._reranker.rerank(question, [c.text[:limit] for c in candidates])
        for r in results:
            candidates[r.index].rerank_score = r.score
        ranked = sorted(results, key=lambda r: r.score, reverse=True)
        return [candidates[r.index] for r in ranked]

    def rerank(self, question: str, candidates: list[Candidate]) -> list[Candidate]:
        """The best top_n candidates, best first (what the LLM gets)."""
        return self.rerank_all(question, candidates)[: self._config.retrieval.top_n]

    def _with_related(self, answer: Answer, top: list[Candidate]) -> Answer:
        """M12: add the closest passages (one per document, best first) to a decline, when any score high enough."""
        bar, limit = self._config.retrieval.related_threshold, self._config.retrieval.related_max
        if bar is None or not limit:
            return answer
        seen: set[str] = set()
        for c in top:
            if c.rerank_score is None or c.rerank_score < bar or c.source in seen:
                continue
            seen.add(c.source)
            answer.related.append(_citation(len(answer.related) + 1, c))
            if len(answer.related) == limit:
                break
        return answer

    @staticmethod
    def _decline(question: str, reason: str, debug: dict[str, Any]) -> Answer:
        return Answer(question, False, NOT_FOUND_MESSAGE, declined_reason=reason, debug=debug)
