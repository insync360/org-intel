"""LLM judge: is the system's answer factually the same as the golden answer?"""

import json
import re
from dataclasses import dataclass

from org_intel.clients.base import ChatClient, Message

CORRECT, PARTIAL, WRONG, ERROR = "correct", "partial", "wrong", "error"

JUDGE_PROMPT = """You grade answers from a company document assistant against a reference answer.

Question: {question}
Reference answer: {reference}
Assistant answer: {answer}

Grade the FACTS, not the wording or length. Citation markers like [1] are fine and must be ignored.
- "correct": every key fact of the reference is present and nothing contradicts it.
- "partial": nothing contradicts the reference, but at least one key fact is missing.
- "wrong": any fact contradicts the reference (a different number, part, document revision, name …),
  or the answer does not address the question.

Reply with JSON only, on one line, for example:
{{"verdict": "partial", "reason": "The 6-month interval is right but the 5,000-cycle limit is missing."}}"""

_VERDICTS = {CORRECT, PARTIAL, WRONG}
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_JSON_OBJECT = re.compile(r"\{.*?\}", re.DOTALL)
# Fallback for almost-JSON (e.g. the reason without its opening quote)
_LOOSE = re.compile(r'"verdict"\s*:\s*"?(correct|partial|wrong)"?\s*,?\s*(?:"reason"\s*:\s*)?(.*)', re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class Verdict:
    verdict: str  # CORRECT | PARTIAL | WRONG | ERROR (judge reply unreadable)
    reason: str


def parse_verdict(raw: str) -> Verdict:
    """Find the JSON object in the judge's reply (it may be fenced or have text around it)."""
    text = _THINK.sub("", raw)
    for candidate in _JSON_OBJECT.findall(text):
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        verdict = str(data.get("verdict", "")).strip().lower()
        if verdict in _VERDICTS:
            return Verdict(verdict, str(data.get("reason", "")).strip())
    loose = _LOOSE.search(text)
    if loose:
        return Verdict(loose.group(1).lower(), loose.group(2).strip().strip('"}').strip())
    return Verdict(ERROR, f"unreadable judge reply: {raw.strip()[:200]}")


class LlmJudge:
    def __init__(self, llm: ChatClient, max_tokens: int, retry_max_tokens: int | None = None) -> None:
        self._llm = llm
        self._max_tokens = max_tokens
        self._retry_max_tokens = retry_max_tokens  # one retry with this budget when the reply is unreadable

    def judge(self, question: str, reference: str, answer: str) -> Verdict:
        prompt = JUDGE_PROMPT.format(question=question, reference=reference, answer=answer)
        verdict = self._ask(prompt, self._max_tokens)
        if verdict.verdict == ERROR and self._retry_max_tokens:
            # Usually the model ran out of tokens while reasoning (empty reply): try once with more room
            verdict = self._ask(prompt, self._retry_max_tokens)
        return verdict

    def _ask(self, prompt: str, max_tokens: int) -> Verdict:
        raw = self._llm.chat([Message("user", prompt)], temperature=0, max_tokens=max_tokens)
        return parse_verdict(raw)
