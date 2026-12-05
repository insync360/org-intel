"""Judge reply parsing and the prompt sent to the judge model (no real LLM)."""

from org_intel.clients.base import Message
from org_intel.evaluation.judge import CORRECT, ERROR, PARTIAL, WRONG, LlmJudge, parse_verdict


def test_clean_json() -> None:
    v = parse_verdict('{"verdict": "correct", "reason": "Same torque, 52 Nm."}')
    assert (v.verdict, v.reason) == (CORRECT, "Same torque, 52 Nm.")


def test_fenced_json_with_text_around_it() -> None:
    raw = 'Here is my grade:\n```json\n{"verdict": "Partial", "reason": "Tolerance missing."}\n```\nDone.'
    assert parse_verdict(raw).verdict == PARTIAL  # case-insensitive


def test_think_block_is_ignored() -> None:
    raw = '<think>{"verdict": "correct"} hmm, no</think>{"verdict": "wrong", "reason": "45 Nm instead of 52 Nm."}'
    assert parse_verdict(raw).verdict == WRONG


def test_almost_json_reason_without_opening_quote() -> None:
    # Seen in the first real run: the judge dropped the quote before the reason
    v = parse_verdict('{"verdict": "partial", "reason": The red tag is right but the quarantine step is missing."}')
    assert (v.verdict, v.reason) == (PARTIAL, "The red tag is right but the quarantine step is missing.")


def test_unknown_verdict_or_garbage_is_error() -> None:
    assert parse_verdict('{"verdict": "maybe", "reason": "?"}').verdict == ERROR
    assert parse_verdict("I think it is fine.").verdict == ERROR
    assert parse_verdict("").verdict == ERROR


def test_judge_sends_question_reference_and_answer_at_temperature_0() -> None:
    class FakeLLM:
        def chat(self, messages: list[Message], **options: object) -> str:
            self.messages, self.options = messages, options
            return '{"verdict": "correct", "reason": "ok"}'

    llm = FakeLLM()
    v = LlmJudge(llm, max_tokens=99).judge("Torque?", "52 Nm.", "52 Nm [1]")
    assert v.verdict == CORRECT
    prompt = llm.messages[0].content
    assert "Question: Torque?" in prompt and "Reference answer: 52 Nm." in prompt and "Assistant answer: 52 Nm [1]" in prompt
    assert llm.options == {"temperature": 0, "max_tokens": 99}
