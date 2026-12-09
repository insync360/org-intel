"""Prompt building and answer parsing (no LLM calls)."""

from org_intel.clients.base import Message
from org_intel.config.client_config import AnswerConfig
from org_intel.query.answerer import NOT_FOUND, Answerer, build_messages, parse_answer
from org_intel.query.retriever import Candidate


def _cand(text: str, source: str = "SPEC-HX-4421_RevB.pdf", version: str = "B") -> Candidate:
    return Candidate(
        id="x", text=text, source=source, doc_no="SPEC-HX-4421", title="Spec", version=version,
        page=1, doc_type="spec", access_level="internal", found_by="hybrid",
    )


def test_prompt_numbers_sources_with_document_revision_and_page() -> None:
    messages = build_messages("Torque?", [_cand("Torque 52 Nm"), _cand("Gasket GK-118")], max_chunk_chars=100)
    assert messages[0].role == "system" and NOT_FOUND in messages[0].content
    user = messages[1].content
    assert "[1] SPEC-HX-4421 Rev B, page 1 (SPEC-HX-4421_RevB.pdf)\nTorque 52 Nm" in user
    assert "[2] SPEC-HX-4421 Rev B" in user
    assert user.endswith("Question: Torque?")


def test_prompt_cuts_long_sources() -> None:
    user = build_messages("q", [_cand("x" * 500)], max_chunk_chars=50)[1].content
    assert "x" * 50 in user and "x" * 51 not in user


def test_parse_valid_citations_in_order_of_use() -> None:
    parsed = parse_answer("52 Nm [2], tightened in a cross pattern [1][2].", n_sources=3)
    assert not parsed.not_found
    assert parsed.cited == [2, 1]
    assert parsed.invalid == []


def test_parse_drops_citations_that_point_nowhere() -> None:
    parsed = parse_answer("52 Nm [1][9]", n_sources=2)
    assert parsed.cited == [1]
    assert parsed.invalid == [9]
    assert "[9]" not in parsed.text


def test_parse_not_found_variants() -> None:
    for raw in ["NOT_FOUND", " NOT_FOUND. ", "NOT_FOUND\nThe sources do not mention it.", ""]:
        assert parse_answer(raw, n_sources=3).not_found, raw


def test_parse_strips_think_blocks() -> None:
    parsed = parse_answer("<think>Source 1 says 52.</think>\n52 Nm [1]", n_sources=1)
    assert parsed.text == "52 Nm [1]"
    assert parsed.cited == [1]


def test_answerer_passes_config_to_the_llm() -> None:
    class FakeLLM:
        def chat(self, messages: list[Message], **options: object) -> str:
            self.options = options
            return "52 Nm [1]"

    llm = FakeLLM()
    parsed = Answerer(llm, AnswerConfig(temperature=0, max_tokens=123, max_chunk_chars=100)).answer("q", [_cand("t")])
    assert parsed.cited == [1]
    assert llm.options == {"temperature": 0, "max_tokens": 123}


class OutOfRoomLLM:
    """The first call spends the whole budget on hidden reasoning (no answer text), like the real model did."""

    def __init__(self, second: str) -> None:
        self.calls: list[dict] = []
        self.second = second

    def chat(self, messages: list[Message], **options: object) -> str:
        self.calls.append(options)
        return "" if len(self.calls) == 1 else self.second


def test_an_empty_reply_is_asked_again_with_reasoning_off() -> None:
    llm = OutOfRoomLLM("Two 10-32 x 3/8 SHCS [1]")
    config = AnswerConfig(temperature=0, max_tokens=3072, max_chunk_chars=100, retry_max_tokens=2048,
                          retry_options={"chat_template_kwargs": {"enable_thinking": False}})
    parsed = Answerer(llm, config).answer("q", [_cand("t")])
    assert parsed.cited == [1] and not parsed.not_found
    assert llm.calls[1] == {"temperature": 0, "max_tokens": 2048, "chat_template_kwargs": {"enable_thinking": False}}


def test_still_empty_is_not_a_real_not_found() -> None:
    parsed = Answerer(OutOfRoomLLM(""), AnswerConfig(temperature=0, max_tokens=10, max_chunk_chars=100,
                                                     retry_max_tokens=10)).answer("q", [_cand("t")])
    assert parsed.not_found and parsed.empty
    assert not parse_answer("NOT_FOUND", 1).empty
