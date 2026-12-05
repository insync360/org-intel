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


def test_filter_is_latest_and_access(config: ClientConfig) -> None:
    assert build_filter("internal", config.retrieval) == 'is_latest == true and access_level in ["public", "internal"]'
    config.retrieval.latest_only = False
    assert build_filter("public", config.retrieval) == 'access_level in ["public"]'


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
