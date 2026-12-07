"""Conversation memory (M8): the rewrite step, with a fake LLM."""

from org_intel.clients.base import Message
from org_intel.query.rewriter import LlmRewriter, Turn, format_history, parse_rewrite


class FakeLLM:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompts: list[str] = []
        self.options: list[dict] = []

    def chat(self, messages: list[Message], **options: object) -> str:
        self.prompts.append(messages[-1].content)
        self.options.append(options)
        return self.reply


def _turns(n: int) -> list[Turn]:
    return [Turn(f"question {i}?", f"answer {i}") for i in range(1, n + 1)]


def test_follow_up_is_rewritten() -> None:
    llm = FakeLLM('{"question": "When does the Lakeside Fasteners contract end?"}')
    r = LlmRewriter(llm, history_turns=3, max_tokens=512, max_answer_chars=600)

    out = r.rewrite("When does the Lakeside one end?",
                    [Turn("Which supplier contracts expire in 2027?", "Lakeside Fasteners Inc. (2027-01-31); ...")])

    assert out.question == "When does the Lakeside Fasteners contract end?"
    assert out.status == "rewritten"
    prompt = llm.prompts[0]
    assert "User: Which supplier contracts expire in 2027?" in prompt
    assert "Assistant: Lakeside Fasteners Inc. (2027-01-31)" in prompt
    assert "Latest question: When does the Lakeside one end?" in prompt
    assert llm.options[0] == {"temperature": 0, "max_tokens": 512}


def test_only_the_last_n_turns_are_sent() -> None:
    llm = FakeLLM('{"question": "q"}')
    LlmRewriter(llm, history_turns=2, max_tokens=512, max_answer_chars=600).rewrite("And then?", _turns(5))
    prompt = llm.prompts[0]
    assert "question 1?" not in prompt and "question 3?" not in prompt
    assert "question 4?" in prompt and "question 5?" in prompt


def test_long_answers_are_cut() -> None:
    text = format_history([Turn("q?", "x" * 50)], max_answer_chars=10)
    assert "x" * 10 + " …" in text and "x" * 11 not in text


def test_standalone_question_comes_back_unchanged() -> None:
    out = parse_rewrite('{"question": "How often must torque wrenches be calibrated?"}',
                        "How often must torque wrenches be calibrated?")
    assert out.status == "unchanged"


def test_reasoning_and_fences_are_ignored() -> None:
    out = parse_rewrite('<think>it means Lakeside</think>```json\n{"question": "Lakeside end date?"}\n```', "x?")
    assert out.question == "Lakeside end date?"


def test_unreadable_reply_keeps_the_original_question() -> None:
    for raw in ["", "Sure! The question is about Lakeside.", '{"question": ""}', '{"other": 1}']:
        out = parse_rewrite(raw, "When does the Lakeside one end?")
        assert (out.question, out.status) == ("When does the Lakeside one end?", "unreadable")


def test_request_options_from_config_are_sent() -> None:
    llm = FakeLLM('{"question": "q"}')
    options = {"chat_template_kwargs": {"enable_thinking": False}}
    LlmRewriter(llm, 3, 1024, 600, options).rewrite("And in November?", _turns(1))
    assert llm.options[0] == {"temperature": 0, "max_tokens": 1024, **options}
