"""M12: the chat route (greetings without a search), closest passages on a decline, suggested follow-ups."""

from pathlib import Path

import pytest

from org_intel.clients.base import Message
from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.query.answerer import Answerer
from org_intel.query.conversation import ChatReplier, Suggester, catalog_text, parse_suggestions
from org_intel.query.pipeline import LOW_SCORE, QueryPipeline
from org_intel.query.retriever import HYBRID, Candidate
from org_intel.query.rewriter import Turn
from org_intel.query.router import CHAT, ROUTER_PROMPT, SEARCH, Router
from org_intel.query.trace import RecordingTrace
from tests.test_query_pipeline import FakeLLM, FakeReranker, FakeRetriever, FakeRouter

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config() -> ClientConfig:
    cfg = load_client_config(ROOT / "config" / "client.yaml")
    cfg.retrieval.top_n = 3
    cfg.retrieval.decline_threshold = -3.0
    cfg.retrieval.related_threshold = -6.0
    cfg.retrieval.related_max = 3
    return cfg


def _cand(i: int, source: str) -> Candidate:
    return Candidate(id=f"c{i}", text=f"passage {i}", source=source, doc_no=source.split(".")[0], title="T",
                     version="1", page=i + 1, doc_type="spec", access_level="internal", found_by=HYBRID)


class FakeChat:
    def __init__(self, reply: str | None) -> None:
        self.reply_text, self.calls = reply, []

    def reply(self, question: str, history: list[Turn], levels: list[str]) -> str | None:
        self.calls.append((question, history, levels))
        return self.reply_text


class FakeSuggester:
    def __init__(self, questions: list[str]) -> None:
        self.questions, self.calls = questions, 0

    def suggest(self, question: str, answer: str, evidence: list[str]) -> list[str]:
        self.calls += 1
        return self.questions


def _pipe(config, route=CHAT, chat=None, scores=(-1.0,), reply="52 Nm [1]", suggester=None, cands=None):
    retriever = FakeRetriever(cands or [_cand(0, "A.pdf")])
    llm = FakeLLM(reply)
    p = QueryPipeline(retriever, FakeReranker(list(scores)), Answerer(llm, config.answer), config, FakeRouter(route),
                      None, None, chat, suggester)
    return p, retriever, llm


# --- the chat route ---------------------------------------------------------------------------------------------

def test_hi_gets_a_reply_without_any_search(config: ClientConfig) -> None:
    chat = FakeChat("Hello! Ask me about SOPs, specifications, QC reports or contracts.")
    p, retriever, llm = _pipe(config, chat=chat)
    a = p.ask("hi", "internal")
    assert a.found and a.route == CHAT and a.citations == []
    assert a.answer.startswith("Hello")
    assert retriever.calls == [] and llm.calls == 0  # no search, no answer call
    assert chat.calls[0][2] == ["public", "internal"]  # the reply only knows what this person may see


def test_chat_reply_saying_search_falls_back_to_search(config: ClientConfig) -> None:
    p, retriever, _ = _pipe(config, chat=FakeChat(None))
    trace = RecordingTrace()
    a = p.ask("Tell me about the torque", "internal", trace=trace)
    assert a.route == SEARCH and a.found and retriever.calls
    assert any(e.step == "fallback" and e.detail["from_route"] == CHAT for e in trace.events)


def test_a_question_with_a_code_never_goes_to_chat(config: ClientConfig) -> None:
    chat = FakeChat("Hello!")
    p, retriever, _ = _pipe(config, chat=chat)
    a = p.ask("hi, what is the torque for HX-4421?", "internal")
    assert chat.calls == [] and a.route == SEARCH and retriever.calls


def test_chat_route_without_a_replier_searches(config: ClientConfig) -> None:
    p, retriever, _ = _pipe(config, chat=None)
    assert p.ask("hello", "internal").route == SEARCH and retriever.calls


def test_chat_replier_returns_none_on_search_and_keeps_facts_out_of_its_prompt() -> None:
    llm = FakeLLM("SEARCH")
    replier = ChatReplier(llm, lambda levels: f"catalog for {levels}", "Plant 2", 256)
    assert replier.reply("what is the torque?", [], ["public"]) is None
    llm.reply = "<think>x</think>Hi! I can answer from 12 documents."
    assert replier.reply("hi", [Turn("q", "a")], ["public"]) == "Hi! I can answer from 12 documents."


def test_catalog_counts_kinds_and_cuts_long_lists() -> None:
    docs = [{"doc_no": f"D{i}", "title": f"Doc {i}", "doc_type": "sop" if i % 2 else "spec"} for i in range(5)]
    text = catalog_text(docs, 2)
    assert text.splitlines()[0] == "5 documents: 3 spec, 2 sop"
    assert "- D0: Doc 0" in text and "... and 3 more" in text and "D4" not in text
    assert catalog_text([], 5) == "(no documents yet)"


def test_router_offers_chat_only_when_on() -> None:
    llm = FakeLLM('{"route": "chat"}')
    assert Router(llm, {}, 100).route("hi") == SEARCH  # off: "chat" is not a valid answer
    assert Router(llm, {}, 100, chat=True).route("hi") == CHAT
    off = ROUTER_PROMPT.format(tables="", question="q", chat="", choices='"sql" | "summary" | "search"')
    assert '"chat"' not in off


# --- closest passages on a decline ------------------------------------------------------------------------------

def test_low_score_decline_carries_closest_passages_one_per_document(config: ClientConfig) -> None:
    cands = [_cand(0, "A.pdf"), _cand(1, "A.pdf"), _cand(2, "B.pdf"), _cand(3, "C.pdf")]
    p, _, llm = _pipe(config, route=SEARCH, scores=(-4.0, -4.5, -5.0, -9.0), cands=cands)
    a = p.ask("why is it 24 months?", "internal")
    assert not a.found and a.declined_reason == LOW_SCORE and llm.calls == 0
    assert [(c.n, c.source) for c in a.related] == [(1, "A.pdf"), (2, "B.pdf")]  # C scored below the bar
    assert a.to_dict()["related"][0]["doc_no"] == "A"


def test_no_related_passages_when_turned_off(config: ClientConfig) -> None:
    config.retrieval.related_threshold = None
    p, _, _ = _pipe(config, route=SEARCH, scores=(-4.0,))
    assert p.ask("why?", "internal").related == []


def test_answers_carry_no_related_passages(config: ClientConfig) -> None:
    p, _, _ = _pipe(config, route=SEARCH, scores=(-1.0,))
    a = p.ask("torque?", "internal")
    assert a.found and a.related == []


# --- suggested follow-ups ---------------------------------------------------------------------------------------

def test_suggestions_come_after_the_answer_only_when_asked(config: ClientConfig) -> None:
    tips = FakeSuggester(["What gasket does HX-4421 use?"])
    p, _, _ = _pipe(config, route=SEARCH, suggester=tips)
    trace = RecordingTrace()
    p.ask("torque?", "internal", trace=trace, suggest=True)
    steps = [e.step for e in trace.events]
    assert steps[-2:] == ["answered", "suggested"]
    assert trace.events[-1].detail["questions"] == ["What gasket does HX-4421 use?"]
    p.ask("torque?", "internal")  # eval and /ask: no extra call
    assert tips.calls == 1


def test_no_suggestions_for_declines_or_chat(config: ClientConfig) -> None:
    tips = FakeSuggester(["x?"])
    p, _, _ = _pipe(config, route=SEARCH, scores=(-9.0,), suggester=tips)
    p.ask("why?", "internal", suggest=True)
    p2, _, _ = _pipe(config, chat=FakeChat("Hi!"), suggester=tips)
    p2.ask("hi", "internal", suggest=True)
    assert tips.calls == 0


def test_parse_suggestions_keeps_clean_new_questions() -> None:
    raw = '```json\n{"questions": ["What  is the gasket?", "torque?", "Same q?", "no mark", "What is the gasket?"]}\n```'
    assert parse_suggestions(raw, "same Q?", 3) == ["What is the gasket?"]
    assert parse_suggestions("not json", "q", 3) == []


def test_suggester_never_fails_the_answer() -> None:
    class Broken:
        def chat(self, messages: list[Message], **options: object) -> str:
            raise RuntimeError("429")

    assert Suggester(Broken(), 3, 100, 1000).suggest("q", "a", ["[1] text"]) == []
    assert Suggester(FakeLLM('{"questions": ["Next one?"]}'), 3, 100, 1000).suggest("q", "a", []) == []
