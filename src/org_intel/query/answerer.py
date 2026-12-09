"""The answer step: build a strict "sources only" prompt, call the LLM, parse its answer and citations."""

import re
from dataclasses import dataclass, field

from org_intel.clients.base import ChatClient, Message
from org_intel.config.client_config import AnswerConfig
from org_intel.query.retriever import Candidate

NOT_FOUND = "NOT_FOUND"

SYSTEM_PROMPT = f"""You answer questions for employees of a manufacturing company, using ONLY the numbered sources given.
Rules:
- Use only facts stated in the sources. Never use outside knowledge and never guess.
- After every fact, cite its source number in square brackets, e.g. [1] or [2][3].
- Be short and exact: give numbers with their units, and name part codes, documents and revisions as written.
- If the sources only partly answer the question, answer that part and say what is missing.
- If the sources do not contain the answer at all, reply with exactly: {NOT_FOUND}"""

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CITATION = re.compile(r"\[(\d+)\]")


@dataclass
class ParsedAnswer:
    text: str
    not_found: bool
    cited: list[int] = field(default_factory=list)  # valid source numbers, in order of first use
    invalid: list[int] = field(default_factory=list)  # numbers that point to no source
    empty: bool = False  # M12.1: no answer text at all (the reasoning used the whole budget): not a real "not found"


def source_label(c: Candidate) -> str:
    rev = f" Rev {c.version}" if c.version else ""
    return f"{c.doc_no}{rev}, page {c.page} ({c.source})"


def source_blocks(sources: list[Candidate], max_chunk_chars: int) -> list[str]:
    """The numbered sources exactly as the model sees them (the faithfulness judge gets the same text, M8)."""
    return [f"[{i}] {source_label(c)}\n{c.text[:max_chunk_chars]}" for i, c in enumerate(sources, start=1)]


def build_messages(question: str, sources: list[Candidate], max_chunk_chars: int) -> list[Message]:
    blocks = source_blocks(sources, max_chunk_chars)
    user = "Sources:\n\n" + "\n\n".join(blocks) + f"\n\nQuestion: {question}"
    return [Message("system", SYSTEM_PROMPT), Message("user", user)]


def parse_answer(raw: str, n_sources: int) -> ParsedAnswer:
    """Strip hidden reasoning, detect NOT_FOUND, and check every [n] points to a real source."""
    text = _THINK.sub("", raw).strip()
    if not text:
        return ParsedAnswer(text="", not_found=True, empty=True)
    if text.strip(" .") == NOT_FOUND or text.startswith(NOT_FOUND):
        return ParsedAnswer(text=text, not_found=True)
    numbers = [int(n) for n in _CITATION.findall(text)]
    valid = list(dict.fromkeys(n for n in numbers if 1 <= n <= n_sources))
    invalid = list(dict.fromkeys(n for n in numbers if not 1 <= n <= n_sources))
    for n in invalid:
        text = text.replace(f"[{n}]", "")  # never show a citation that leads nowhere
    return ParsedAnswer(text=text.strip(), not_found=False, cited=valid, invalid=invalid)


class Answerer:
    def __init__(self, llm: ChatClient, config: AnswerConfig) -> None:
        self._llm = llm
        self._config = config

    def answer(self, question: str, sources: list[Candidate]) -> ParsedAnswer:
        messages = build_messages(question, sources, self._config.max_chunk_chars)
        raw = self._llm.chat(messages, temperature=self._config.temperature, max_tokens=self._config.max_tokens)
        parsed = parse_answer(raw, len(sources))
        if parsed.empty and self._config.retry_max_tokens:  # M12.1: out of room before the answer: once more
            raw = self._llm.chat(messages, temperature=self._config.temperature,
                                 max_tokens=self._config.retry_max_tokens, **self._config.retry_options)
            parsed = parse_answer(raw, len(sources))
        return parsed
