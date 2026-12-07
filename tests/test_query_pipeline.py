"""The query pipeline with fakes: every decline reason, the happy path, filters and reranking."""

from pathlib import Path
from typing import Any

import pytest

from org_intel.clients.base import Message, RerankResult
from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.query.answerer import Answerer
from org_intel.query.pipeline import (
    LLM_NOT_FOUND,
    LOW_SCORE,
    NO_CANDIDATES,
    NO_CITATION,
    NOT_FOUND_MESSAGE,
    UNKNOWN_ID,
    QueryPipeline,
)
from org_intel.query.retriever import (
    EXACT_ID,
    HYBRID,
    Candidate,
    HybridRetriever,
    UnknownAccessLevelError,
    allowed_levels,
    SUMMARY_CHUNKS,
    build_filter,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config() -> ClientConfig:
    cfg = load_client_config(ROOT / "config" / "client.yaml")
    cfg.retrieval.top_n = 2
    cfg.retrieval.decline_threshold = -3.0
    return cfg


def _cand(i: int, text: str = "", source: str = "SPEC-HX-4421_RevB.pdf") -> Candidate:
    return Candidate(
        id=f"c{i}", text=f"Spec HX-4421 (SPEC-HX-4421 Rev B)\n{text or f'chunk {i}'}", source=source,
        doc_no="SPEC-HX-4421", title="Spec", version="B", page=1, doc_type="spec",
        access_level="internal", found_by=HYBRID,
    )


class FakeRetriever:
    def __init__(self, candidates: list[Candidate], known: set[str] = frozenset({"HX-4421"})) -> None:
        self.candidates = candidates
        self.known = known
        self.calls: list[tuple[str, list[str], str]] = []

    def unknown_ids(self, codes: list[str]) -> list[str]:
        return [c for c in codes if c not in self.known]

    def retrieve(self, question: str, codes: list[str], access_level: str) -> list[Candidate]:
        self.calls.append((question, codes, access_level))
        return self.candidates


class FakeReranker:
    def __init__(self, scores: list[float]) -> None:
        self.scores = scores

    def rerank(self, query: str, passages: list[str]) -> list[RerankResult]:
        return sorted((RerankResult(i, s) for i, s in enumerate(self.scores)), key=lambda r: -r.score)


class FakeLLM:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls = 0

    def chat(self, messages: list[Message], **options: object) -> str:
        self.calls += 1
        return self.reply


def _pipeline(config, candidates, scores, reply="52 Nm [1]", known=frozenset({"HX-4421"})):
    llm = FakeLLM(reply)
    retriever = FakeRetriever(candidates, set(known))
    p = QueryPipeline(retriever, FakeReranker(scores), Answerer(llm, config.answer), config)
    return p, retriever, llm


def test_happy_path_answers_with_citations_from_best_reranked(config: ClientConfig) -> None:
    cands = [_cand(0, "Gasket GK-118"), _cand(1, "Torque for tie-bolts 52 Nm"), _cand(2, "Plates 40")]
    p, retriever, _ = _pipeline(config, cands, scores=[-2.0, -1.0, -2.5])

    a = p.ask("What is the tie-bolt torque for HX-4421?")

    assert a.found and a.declined_reason is None
    assert a.answer == "52 Nm [1]"
    assert len(a.citations) == 1
    c = a.citations[0]
    assert (c.n, c.source, c.version, c.page) == (1, "SPEC-HX-4421_RevB.pdf", "B", 1)
    assert c.snippet == "Torque for tie-bolts 52 Nm"  # best rerank score = source [1]; context line removed
    assert retriever.calls == [("What is the tie-bolt torque for HX-4421?", ["HX-4421"], "internal")]
    assert a.debug["top_rerank_score"] == -1.0
    assert len(a.debug["sources"]) == 2  # top_n


def test_unknown_code_declines_without_searching(config: ClientConfig) -> None:
    p, retriever, llm = _pipeline(config, [_cand(0)], [-1.0])
    a = p.ask("What is the tie-bolt torque for HX-4471?")
    assert (a.found, a.declined_reason, a.answer) == (False, UNKNOWN_ID, NOT_FOUND_MESSAGE)
    assert retriever.calls == [] and llm.calls == 0


def test_one_known_code_is_enough_to_continue(config: ClientConfig) -> None:
    p, retriever, _ = _pipeline(config, [_cand(0)], [-1.0])
    a = p.ask("Compare HX-4421 with HX-4471")
    assert a.found
    assert retriever.calls[0][1] == ["HX-4421"]  # only the known code is searched
    assert a.debug["unknown_ids"] == ["HX-4471"]


def test_no_candidates_declines(config: ClientConfig) -> None:
    p, _, llm = _pipeline(config, [], [])
    assert p.ask("anything at all?").declined_reason == NO_CANDIDATES
    assert llm.calls == 0


def test_low_rerank_score_declines_without_llm(config: ClientConfig) -> None:
    p, _, llm = _pipeline(config, [_cand(0), _cand(1)], [-3.5, -4.0])
    a = p.ask("What warranty is in the Rheinmetall contract?")
    assert a.declined_reason == LOW_SCORE
    assert llm.calls == 0


def test_llm_not_found_declines(config: ClientConfig) -> None:
    p, _, _ = _pipeline(config, [_cand(0)], [-1.0], reply="NOT_FOUND")
    assert p.ask("How many defects in December 2026?").declined_reason == LLM_NOT_FOUND


def test_answer_without_valid_citation_is_not_trusted(config: ClientConfig) -> None:
    p, _, _ = _pipeline(config, [_cand(0)], [-1.0], reply="52 Nm, I think [7]")
    a = p.ask("Torque?")
    assert a.declined_reason == NO_CITATION
    assert a.debug["invalid_citations"] == [7]
    assert a.debug["uncited_answer"] == "52 Nm, I think"


def test_unknown_access_level_is_rejected(config: ClientConfig) -> None:
    p, _, _ = _pipeline(config, [_cand(0)], [-1.0])
    with pytest.raises(UnknownAccessLevelError):
        p.ask("What is HX-4471?", access_level="top-secret")


# --- filters ----------------------------------------------------------------------------

def test_allowed_levels_are_own_and_lower(config: ClientConfig) -> None:
    levels = config.retrieval.access_levels
    assert allowed_levels("public", levels) == ["public"]
    assert allowed_levels("internal", levels) == ["public", "internal"]
    assert allowed_levels("confidential", levels) == ["public", "internal", "confidential"]


def test_filter_is_latest_access_and_chunk_kind(config: ClientConfig) -> None:
    assert build_filter("internal", config.retrieval) ==         'is_latest == true and access_level in ["public", "internal"] and chunk_index >= 0'
    config.retrieval.latest_only = False
    assert build_filter("public", config.retrieval, SUMMARY_CHUNKS) == 'access_level in ["public"] and chunk_index == -1'


# --- HybridRetriever with a fake store --------------------------------------------------

class FakeStore:
    def __init__(self) -> None:
        self.filters: list[str] = []

    @staticmethod
    def _row(i: int) -> dict[str, Any]:
        return {"id": f"c{i}", "text": f"t{i}", "source": "s.pdf", "doc_no": "D", "title": "T", "version": "1",
                "page": 1, "doc_type": "sop", "access_level": "internal"}

    def hybrid_search(self, vector, text, limit, filter_expr, rrf_k):
        self.filters.append(filter_expr)
        return [self._row(0), self._row(1)]

    def chunks_containing(self, code, limit, filter_expr=""):
        self.filters.append(filter_expr)
        return [self._row(1), self._row(2)]

    def id_exists(self, code):
        return code == "HX-4421"


class FakeEmbedder:
    def embed_documents(self, texts):
        return [[0.0] for _ in texts]

    def embed_query(self, text):
        return [0.0]


def test_hybrid_retriever_merges_exact_id_hits_without_duplicates(config: ClientConfig) -> None:
    store = FakeStore()
    retriever = HybridRetriever(store, FakeEmbedder(), config.retrieval)
    cands = retriever.retrieve("q", ["HX-4421"], "internal")
    assert [(c.id, c.found_by) for c in cands] == [("c0", HYBRID), ("c1", HYBRID), ("c2", EXACT_ID)]
    assert set(store.filters) == {build_filter("internal", config.retrieval)}
    assert retriever.unknown_ids(["HX-4421", "HX-4471"]) == ["HX-4471"]


# --- routing (M6) ------------------------------------------------------------------------

from org_intel.query.pipeline import _sql_citations  # noqa: E402
from org_intel.query.router import SEARCH, SQL, SUMMARY  # noqa: E402
from org_intel.query.sql_route import NO_ROWS, SqlOutcome  # noqa: E402
from org_intel.stores.postgres_store import QueryResult  # noqa: E402


class FakeRouter:
    def __init__(self, route: str) -> None:
        self.route_to = route
        self.calls = 0

    def route(self, question: str) -> str:
        self.calls += 1
        return self.route_to


class FakeSql:
    def __init__(self, outcome: SqlOutcome) -> None:
        self.outcome = outcome
        self.levels: list[list[str]] = []

    def answer(self, question: str, levels: list[str], trace=None) -> SqlOutcome:
        self.levels.append(levels)
        return self.outcome


class SummaryRetriever(FakeRetriever):
    def __init__(self, candidates, summaries) -> None:
        super().__init__(candidates)
        self.summaries = summaries
        self.summary_calls = 0

    def retrieve_summaries(self, question: str, access_level: str, limit: int) -> list[Candidate]:
        self.summary_calls += 1
        return self.summaries


ROWS = QueryResult(["supplier", "sources"], [("Lakeside Fasteners Inc.", "CTR-2026-009.pdf")], False)
SQL_ANSWER = SqlOutcome("No. Lakeside's contract has no warranty clause.", sql="SELECT ...", result=ROWS,
                        sources=[{"source": "CTR-2026-009.pdf", "doc_no": "CTR-2026-009", "version": "1",
                                  "title": "Supply Agreement", "summary": "s"}])


def _routed(config, route, sql_outcome=SQL_ANSWER, summaries=(), scores=(-1.0,), reply="52 Nm [1]"):
    retriever = SummaryRetriever([_cand(0)], list(summaries))
    sql = FakeSql(sql_outcome)
    router = FakeRouter(route)
    p = QueryPipeline(retriever, FakeReranker(list(scores)), Answerer(FakeLLM(reply), config.answer), config,
                      router, sql)
    return p, retriever, sql, router


def test_sql_route_answers_with_document_citations(config: ClientConfig) -> None:
    p, retriever, sql, _ = _routed(config, SQL)
    a = p.ask("Does the Lakeside contract include a warranty?", "confidential")
    assert a.found and a.route == SQL and a.answer.startswith("No.")
    assert [(c.n, c.source, c.page) for c in a.citations] == [(1, "CTR-2026-009.pdf", 1)]
    assert "supplier=Lakeside Fasteners Inc." in a.citations[0].snippet
    assert sql.levels == [["public", "internal", "confidential"]]
    assert retriever.calls == []  # search never ran
    assert a.debug["route"] == SQL and a.debug["sql"] == "SELECT ..."


def test_sql_route_falls_back_to_search(config: ClientConfig) -> None:
    p, retriever, _, _ = _routed(config, SQL, sql_outcome=SqlOutcome(None, reason=NO_ROWS))
    a = p.ask("What warranty is in the Rheinmetall contract?")
    assert a.found and a.route == SEARCH and a.answer == "52 Nm [1]"
    assert len(retriever.calls) == 1 and a.debug["fallback"] == "sql:no_rows"


def test_summary_route_uses_summary_chunks(config: ClientConfig) -> None:
    summary = _cand(9, "Summary: brazing leaks rose every month", source="QB-2026-Q3.pdf")
    p, retriever, _, _ = _routed(config, SUMMARY, summaries=[summary], reply="Brazing leaks rose [1]")
    a = p.ask("What were the main quality issues in Q3 2026?")
    assert a.found and a.route == SUMMARY and a.citations[0].source == "QB-2026-Q3.pdf"
    assert retriever.summary_calls == 1 and retriever.calls == []


def test_summary_route_falls_back_to_search_when_it_declines(config: ClientConfig) -> None:
    p, retriever, _, _ = _routed(config, SUMMARY, summaries=[])
    a = p.ask("Main issues?")
    assert a.found and a.route == SEARCH and a.debug["fallback"] == "summary:no_candidates"


def test_unknown_code_declines_before_routing(config: ClientConfig) -> None:
    p, _, sql, router = _routed(config, SQL)
    a = p.ask("How many defects did WELD-05 produce?")
    assert a.declined_reason == UNKNOWN_ID and router.calls == 0 and sql.levels == []


def test_routing_off_never_calls_the_router(config: ClientConfig) -> None:
    config.routing.enabled = False
    p, retriever, _, router = _routed(config, SQL)
    a = p.ask("How many leaks?")
    assert a.route == SEARCH and router.calls == 0 and len(retriever.calls) == 1


def test_sql_citations_fall_back_to_summary_snippet() -> None:
    outcome = SqlOutcome("x", result=QueryResult(["n"], [(3,)], False),
                         sources=[{"source": "A.pdf", "doc_no": "A", "version": "1", "title": "T", "summary": "Sum."}])
    assert _sql_citations(outcome)[0].snippet == "Sum."


# --- M8: conversation memory ----------------------------------------------------------------------

class FakeRewriter:
    def __init__(self, standalone: str, status: str = "rewritten") -> None:
        from org_intel.query.rewriter import Rewrite
        self.result = Rewrite(standalone, status)
        self.calls: list[tuple[str, list]] = []

    def rewrite(self, question, history):
        self.calls.append((question, list(history)))
        return self.result


def _memory_pipeline(config, rewriter, known=frozenset({"HX-4421"})):
    llm = FakeLLM("52 Nm [1]")
    retriever = FakeRetriever([_cand(0, "Torque for tie-bolts 52 Nm")], set(known))
    p = QueryPipeline(retriever, FakeReranker([-1.0]), Answerer(llm, config.answer), config, rewriter=rewriter)
    return p, retriever


def test_follow_up_is_answered_from_the_rewritten_question(config: ClientConfig) -> None:
    from org_intel.query.rewriter import Turn
    rewriter = FakeRewriter("What is the tie-bolt torque for HX-4421?")
    p, retriever = _memory_pipeline(config, rewriter)
    history = [Turn("Tell me about HX-4421", "A plate heat exchanger.")]

    a = p.ask("And its tie-bolt torque?", history=history)

    assert rewriter.calls == [("And its tie-bolt torque?", history)]
    assert retriever.calls[0][:2] == ("What is the tie-bolt torque for HX-4421?", ["HX-4421"])  # code found after rewrite
    assert a.question == "And its tie-bolt torque?"  # what the user typed
    assert a.rewritten_question == "What is the tie-bolt torque for HX-4421?"
    assert a.debug["rewrite"] == "rewritten"
    assert a.to_dict()["rewritten_question"] == "What is the tie-bolt torque for HX-4421?"


def test_empty_history_is_a_new_chat_without_a_rewrite_call(config: ClientConfig) -> None:
    rewriter = FakeRewriter("should not be used")
    p, retriever = _memory_pipeline(config, rewriter)
    for history in (None, []):
        a = p.ask("What is the tie-bolt torque for HX-4421?", history=history)
        assert a.rewritten_question is None and "rewrite" not in a.debug
    assert rewriter.calls == []
    assert retriever.calls[0][0] == "What is the tie-bolt torque for HX-4421?"


def test_unknown_code_check_runs_on_the_rewritten_question(config: ClientConfig) -> None:
    from org_intel.query.rewriter import Turn
    p, retriever = _memory_pipeline(config, FakeRewriter("What is the torque for the mounting studs on HX-4471?"))
    a = p.ask("And for HX-4471?", history=[Turn("Torque for the HX-4412 studs?", "28 Nm.")])
    assert (a.found, a.declined_reason) == (False, UNKNOWN_ID)
    assert a.question == "And for HX-4471?" and a.rewritten_question.endswith("HX-4471?")
    assert retriever.calls == []


# --- M8: the live trace -------------------------------------------------------------------------------

def _traced(p, *args, **kwargs):
    from org_intel.query.trace import RecordingTrace
    trace = RecordingTrace()
    answer = p.ask(*args, trace=trace, **kwargs)
    return answer, trace


def test_trace_of_a_search_answer(config: ClientConfig) -> None:
    p, _, _ = _pipeline(config, [_cand(0, "Torque for tie-bolts 52 Nm"), _cand(1)], scores=[-1.0, -2.0])
    a, trace = _traced(p, "What is the tie-bolt torque for HX-4421?")
    assert trace.steps == ["understood", "routed", "passages_found", "reranked", "answered"]
    assert trace.last("understood")["access_level"] == "internal"
    assert trace.last("routed")["route"] == SEARCH and trace.last("routed")["codes"] == ["HX-4421"]
    assert trace.last("passages_found") == {"count": 2, "found_by": {"hybrid": 2}, "kind": "chunks"}
    reranked = trace.last("reranked")
    assert reranked["best_score"] == -1.0 and reranked["passed"] is True and reranked["threshold"] == -3.0
    assert trace.last("answered")["answer"] == a.to_dict()  # the stream's last event IS the /ask answer
    assert all(e.elapsed_ms >= 0 for e in trace.events)


def test_trace_of_an_sql_answer(config: ClientConfig) -> None:
    p, _, _, _ = _routed(config, SQL)
    a, trace = _traced(p, "Does the Lakeside contract include a warranty?", "confidential")
    assert trace.steps == ["understood", "routed", "answered"]  # the fake SQL route emits its own steps
    assert trace.last("answered")["route"] == SQL


def test_trace_of_sql_falling_back_to_search(config: ClientConfig) -> None:
    p, _, _, _ = _routed(config, SQL, sql_outcome=SqlOutcome(None, reason=NO_ROWS))
    _, trace = _traced(p, "Which contracts have no warranty clause?")
    assert trace.steps == ["understood", "routed", "fallback", "passages_found", "reranked", "answered"]
    assert trace.last("fallback") == {"from_route": SQL, "reason": NO_ROWS, "to_route": SEARCH}


def test_trace_of_summary_falling_back(config: ClientConfig) -> None:
    p, _, _, _ = _routed(config, SUMMARY, summaries=[])
    _, trace = _traced(p, "Main issues?")
    assert trace.steps == ["understood", "routed", "passages_found", "fallback", "passages_found", "reranked", "answered"]
    assert trace.events[2].detail["kind"] == "summaries" and trace.events[4].detail["kind"] == "chunks"


def test_trace_of_an_unknown_code(config: ClientConfig) -> None:
    p, _, _ = _pipeline(config, [_cand(0)], [-1.0])
    a, trace = _traced(p, "What is the tie-bolt torque for HX-4471?")
    assert trace.steps == ["understood", "declined"]
    assert trace.last("declined")["reason"] == UNKNOWN_ID and trace.last("declined")["answer"] == a.to_dict()


def test_trace_of_a_low_score_decline(config: ClientConfig) -> None:
    p, _, _ = _pipeline(config, [_cand(0)], [-3.5])
    _, trace = _traced(p, "What warranty is in the Rheinmetall contract?")
    assert trace.steps[-2:] == ["reranked", "declined"] and trace.last("reranked")["passed"] is False


def test_trace_of_a_follow_up(config: ClientConfig) -> None:
    from org_intel.query.rewriter import Turn
    p, _ = _memory_pipeline(config, FakeRewriter("What is the tie-bolt torque for HX-4421?"))
    _, trace = _traced(p, "And its torque?", history=[Turn("Tell me about HX-4421", "A heat exchanger.")])
    assert trace.steps[:2] == ["understood", "rewritten"]
    assert trace.last("understood")["follow_up"] is True
    assert trace.last("rewritten") == {"typed": "And its torque?", "question": "What is the tie-bolt torque for HX-4421?",
                                       "status": "rewritten"}


def test_no_trace_gives_the_same_answer(config: ClientConfig) -> None:
    p, _, _ = _pipeline(config, [_cand(0, "Torque for tie-bolts 52 Nm")], [-1.0])
    plain = p.ask("What is the tie-bolt torque for HX-4421?").to_dict()
    traced, _ = _traced(p, "What is the tie-bolt torque for HX-4421?")
    assert plain == traced.to_dict()


# --- M8 Part C: evidence for the faithfulness judge ------------------------------------------------------

def test_search_answer_carries_the_passages_the_model_read(config: ClientConfig) -> None:
    p, _, _ = _pipeline(config, [_cand(0, "Torque for tie-bolts 52 Nm")], [-1.0])
    a = p.ask("What is the tie-bolt torque for HX-4421?")
    assert len(a.evidence) == 1 and a.evidence[0].startswith("[1] ") and "52 Nm" in a.evidence[0]
    assert "evidence" not in a.to_dict()  # the API response doesn't grow


def test_sql_answer_carries_its_rows(config: ClientConfig) -> None:
    p, _, _, _ = _routed(config, SQL)
    a = p.ask("Does the Lakeside contract include a warranty?", "confidential")
    assert a.evidence == ["Database query:\nSELECT ...\n\nQuery result:\nsupplier | sources\n"
                          "Lakeside Fasteners Inc. | CTR-2026-009.pdf"]
