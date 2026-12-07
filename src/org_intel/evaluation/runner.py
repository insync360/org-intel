"""Run golden questions through the real query pipeline and score each one; summarise per failure type."""

import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from org_intel.evaluation.judge import (CORRECT, ERROR, FAITHFUL, PARTIAL, PARTLY, UNFAITHFUL, WRONG, Faithfulness,
                                       Verdict)
from org_intel.evaluation.metrics import (citation_hit, mean, must_contain_score, percentile, precision_at_k,
                                          recall_at_k, reciprocal_rank)
from org_intel.query.pipeline import Answer, Found
from org_intel.query.retriever import Candidate
from org_intel.query.rewriter import Turn


class EvalPipeline(Protocol):
    """The QueryPipeline methods evaluation uses."""

    def find_candidates(self, question: str, access_level: str) -> Found: ...

    def rerank_all(self, question: str, candidates: list[Candidate]) -> list[Candidate]: ...

    def ask(self, question: str, access_level: str | None = None, history: list[Turn] | None = None) -> Answer: ...


class Judge(Protocol):
    def judge(self, question: str, reference: str, answer: str) -> Verdict: ...


class FaithJudge(Protocol):
    def check(self, question: str, evidence: list[str], answer: str) -> Faithfulness: ...


@dataclass
class Row:
    """Everything measured for one golden question."""

    id: str
    question: str
    failure_type: str
    answerable: bool
    expected_sources: list[str]
    reference: str
    answer: str = ""
    found: bool = False  # the system gave an answer (did not decline)
    declined_reason: str | None = None
    cited_sources: list[str] = field(default_factory=list)
    recall_at_k: float | None = None  # answerable only
    precision_at_k: float | None = None  # M8: share of the top-k passages from a right document (answerable only)
    mrr_hybrid: float | None = None  # first right chunk, retrieval order
    mrr_rerank: float | None = None  # first right chunk, after reranking
    top_rerank_score: float | None = None
    key_facts: float | None = None  # share of must_contain facts in the answer
    citation_hit: bool | None = None
    verdict: str | None = None  # judge: correct | partial | wrong | error; None if not judged
    reason: str = ""
    route: str = "search"  # route that produced the answer or decline (M6): sql | summary | search
    fallback: str = ""  # e.g. "sql:no_rows" when the chosen route handed over to search
    history: list[dict[str, str]] = field(default_factory=list)  # M8: earlier turns sent with a follow-up
    rewritten_question: str | None = None  # M8: the standalone question the follow-up became
    read_ok: bool | None = None  # M8: the question searched with names what the follow-up refers to (golden read_as)
    faithfulness: str | None = None  # M8: faithful | partly | unfaithful | error; None if not checked
    unsupported: list[str] = field(default_factory=list)  # M8: claims the faithfulness judge found no source for
    ask_seconds: float = 0.0  # M8: time of pipeline.ask alone (the latency a user waits), without scoring/judging
    seconds: float = 0.0

    @property
    def outcome(self) -> str:
        """One word for the scorecard: was this question handled right?"""
        if not self.answerable:
            return "correct_decline" if not self.found else "answered_unanswerable"
        if not self.found:
            return "false_decline"
        return self.verdict or "not_judged"


def score_retrieval(row: Row, pipeline: EvalPipeline, access_level: str, k: int) -> None:
    """Scored on the question the system actually searched with: a follow-up's rewritten question (M8)."""
    question = row.rewritten_question or row.question
    found = pipeline.find_candidates(question, access_level)
    hybrid = [c.source for c in found.candidates]
    reranked = pipeline.rerank_all(question, list(found.candidates))
    ranked = [c.source for c in reranked]
    row.top_rerank_score = reranked[0].rerank_score if reranked else None
    if row.answerable:
        row.recall_at_k = recall_at_k(ranked, row.expected_sources, k)
        row.precision_at_k = precision_at_k(ranked, row.expected_sources, k)
        row.mrr_hybrid = reciprocal_rank(hybrid, row.expected_sources)
        row.mrr_rerank = reciprocal_rank(ranked, row.expected_sources)


def score_faithfulness(row: Row, answer: Answer, faith: FaithJudge | None) -> None:
    """Every answer the system gave (unanswerable ones too: a made-up answer should show up as unfaithful)."""
    if faith is None or not answer.found:
        return
    result = faith.check(answer.question if not answer.rewritten_question else answer.rewritten_question,
                         answer.evidence, answer.answer)
    row.faithfulness, row.unsupported = result.verdict, list(result.unsupported)


def score_answer(row: Row, answer: Answer, facts: list[str], judge: Judge | None) -> None:
    row.found = answer.found
    row.answer = answer.answer
    row.declined_reason = answer.declined_reason
    row.cited_sources = list(dict.fromkeys(c.source for c in answer.citations))
    row.route = answer.route
    row.fallback = str(answer.debug.get("fallback", ""))
    if not row.answerable:
        return
    row.key_facts = must_contain_score(answer.answer if answer.found else "", facts)
    if answer.found:
        row.citation_hit = citation_hit(row.cited_sources, row.expected_sources)
        if judge is not None:
            verdict = judge.judge(judge_question(row), row.reference, answer.answer)
            row.verdict, row.reason = verdict.verdict, verdict.reason
    else:
        row.reason = f"declined ({answer.declined_reason})"


def read_ok(searched: str, read_as: list[str] | None) -> bool | None:
    """Did the question the system worked with contain every word the follow-up refers to? None: not a follow-up."""
    if not read_as:
        return None
    return all(term.lower() in searched.lower() for term in read_as)


def judge_question(row: Row) -> str:
    """The question as the judge sees it: a follow-up comes with its earlier turns, so "the Lakeside one" has
    a meaning (judged on what the user asked, not on the system's own rewrite)."""
    if not row.history:
        return row.question
    earlier = " ".join(f'User: "{t["question"]}" Assistant: "{t["answer"]}"' for t in row.history)
    return f"(Earlier in the conversation: {earlier}) {row.question}"


def evaluate_question(
    q: dict[str, Any], pipeline: EvalPipeline, judge: Judge | None, access_level: str, k: int, memory: bool = True,
    faith: FaithJudge | None = None,
) -> Row:
    """`memory` False: follow-ups are asked without their history (the A/B test for conversation memory)."""
    start = time.perf_counter()
    row = Row(
        id=q["id"], question=q["question"], failure_type=q["failure_type"], answerable=q["answerable"],
        expected_sources=list(q.get("source_docs") or []), reference=q["answer"],
        history=list(q.get("history") or []),
    )
    history = [Turn(t["question"], t["answer"]) for t in row.history] if memory else []
    asked = time.perf_counter()
    answer = pipeline.ask(row.question, access_level, history)
    row.ask_seconds = round(time.perf_counter() - asked, 2)
    row.rewritten_question = answer.rewritten_question
    row.read_ok = read_ok(row.rewritten_question or row.question, q.get("read_as"))
    score_retrieval(row, pipeline, access_level, k)
    score_answer(row, answer, list(q.get("must_contain") or []), judge)
    score_faithfulness(row, answer, faith)
    row.seconds = round(time.perf_counter() - start, 2)
    return row


def evaluate(
    questions: list[dict[str, Any]],
    pipeline: EvalPipeline,
    judge: Judge | None,
    access_level: str,
    k: int,
    progress: Callable[[Row], None] | None = None,
    memory: bool = True,
    faith: FaithJudge | None = None,
) -> list[Row]:
    rows = []
    for q in questions:
        row = evaluate_question(q, pipeline, judge, access_level, k, memory, faith)
        rows.append(row)
        if progress:
            progress(row)
    return rows


# --- summary -------------------------------------------------------------------------------

def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


def summarise_group(rows: list[Row]) -> dict[str, Any]:
    answerable = [r for r in rows if r.answerable]
    unanswerable = [r for r in rows if not r.answerable]
    answered = [r for r in answerable if r.found]
    verdicts = [r.verdict for r in answered]
    return {
        "n": len(rows),
        "answerable": len(answerable),
        "recall_at_k": _round(mean([r.recall_at_k for r in answerable if r.recall_at_k is not None])),
        "mrr_hybrid": _round(mean([r.mrr_hybrid for r in answerable if r.mrr_hybrid is not None])),
        "mrr_rerank": _round(mean([r.mrr_rerank for r in answerable if r.mrr_rerank is not None])),
        "correct": verdicts.count(CORRECT),
        "partial": verdicts.count(PARTIAL),
        "wrong": verdicts.count(WRONG),
        "judge_errors": verdicts.count(ERROR),
        "key_facts": _round(mean([r.key_facts for r in answerable if r.key_facts is not None])),
        "citation_hits": sum(1 for r in answered if r.citation_hit),
        "answered": len(answered),
        "false_declines": len(answerable) - len(answered),
        "unanswerable": len(unanswerable),
        "correct_declines": sum(1 for r in unanswerable if not r.found),
        "routes": dict(sorted(Counter(r.route for r in rows).items())),
        "follow_ups": sum(1 for r in rows if r.read_ok is not None),
        "read_ok": sum(1 for r in rows if r.read_ok),
        "precision_at_k": _round(mean([r.precision_at_k for r in answerable if r.precision_at_k is not None])),
        "faith_checked": sum(1 for r in rows if r.faithfulness is not None),
        "faithful": sum(1 for r in rows if r.faithfulness == FAITHFUL),
        "partly_faithful": sum(1 for r in rows if r.faithfulness == PARTLY),
        "unfaithful": sum(1 for r in rows if r.faithfulness == UNFAITHFUL),
        "faith_errors": sum(1 for r in rows if r.faithfulness == ERROR),
        "latency_p50": _round(percentile([r.ask_seconds for r in rows], 0.50)),
        "latency_p95": _round(percentile([r.ask_seconds for r in rows], 0.95)),
    }


def summarise(rows: list[Row]) -> dict[str, Any]:
    """Overall numbers plus one block per failure type (in golden-set order)."""
    types = list(dict.fromkeys(r.failure_type for r in rows))
    overall = summarise_group(rows)
    n_ans, n_unans = overall["answerable"], overall["unanswerable"]
    overall["accuracy"] = _round(overall["correct"] / n_ans) if n_ans else None
    overall["false_decline_rate"] = _round(overall["false_declines"] / n_ans) if n_ans else None
    overall["correct_decline_rate"] = _round(overall["correct_declines"] / n_unans) if n_unans else None
    return {"overall": overall, "by_type": {t: summarise_group([r for r in rows if r.failure_type == t]) for t in types}}
