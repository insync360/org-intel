"""Conversation memory (M8): rewrite a follow-up into a question that stands on its own.

"When does the Lakeside one end?" after "Which supplier contracts expire in 2027?" becomes
"When does the Lakeside Fasteners contract end?". Everything after this step (code check, router, SQL, search,
answer) gets the standalone question, so none of it needs to know about the conversation.

The API keeps no conversation: the caller sends the last turns with each question, and an empty history means a
new chat (no rewrite call at all). If the model's reply can't be read, the original question is used: the rewrite
can make a follow-up work, but never breaks a question.
"""

from dataclasses import dataclass
from typing import Any, Protocol

from org_intel.clients.base import ChatClient, Message
from org_intel.clients.replies import find_json_object

REWRITE_PROMPT = """You help a company document assistant understand follow-up questions.

Conversation so far:
{history}

Latest question: {question}

Rewrite the latest question so that it can be understood WITHOUT the conversation:
- Replace words like "it", "they", "that one", "the Lakeside one", "those two", "and in November?" with what they
  refer to in the conversation (full supplier names, part codes, document numbers, months).
- Keep every code, name, number and date exactly as written. Do not add facts the question does not ask about.
- If the latest question already stands on its own (for example, it changes the topic), return it unchanged.
- Do not answer the question.

Reply with JSON only: {{"question": "<the standalone question>"}}"""


@dataclass(frozen=True)
class Turn:
    """One earlier exchange in the conversation."""

    question: str
    answer: str


@dataclass(frozen=True)
class Rewrite:
    question: str  # the standalone question (the original one if the rewrite failed)
    status: str  # "rewritten" | "unchanged" | "unreadable"


class QuestionRewriter(Protocol):
    def rewrite(self, question: str, history: list[Turn]) -> Rewrite: ...


def format_history(history: list[Turn], max_answer_chars: int) -> str:
    lines = []
    for turn in history:
        answer = turn.answer if len(turn.answer) <= max_answer_chars else turn.answer[:max_answer_chars] + " …"
        lines += [f"User: {turn.question}", f"Assistant: {answer}"]
    return "\n".join(lines)


def parse_rewrite(raw: str, original: str) -> Rewrite:
    data = find_json_object(raw)
    text = str(data.get("question", "")).strip() if data else ""
    if not text:
        return Rewrite(original, "unreadable")
    return Rewrite(text, "unchanged" if text == original.strip() else "rewritten")


class LlmRewriter:
    def __init__(self, llm: ChatClient, history_turns: int, max_tokens: int, max_answer_chars: int,
                 request_options: dict[str, Any] | None = None) -> None:
        self._llm = llm
        self._options = dict(request_options or {})  # from config, e.g. hidden reasoning off
        self._turns = history_turns
        self._max_tokens = max_tokens
        self._max_answer_chars = max_answer_chars

    def rewrite(self, question: str, history: list[Turn]) -> Rewrite:
        recent = history[-self._turns:]
        prompt = REWRITE_PROMPT.format(history=format_history(recent, self._max_answer_chars), question=question)
        raw = self._llm.chat([Message("user", prompt)], temperature=0, max_tokens=self._max_tokens, **self._options)
        return parse_rewrite(raw, question)
