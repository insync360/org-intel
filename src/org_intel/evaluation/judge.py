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


# --- M8: faithfulness: is every claim in the answer backed by the text the model was given? ----------------

FAITHFUL, PARTLY, UNFAITHFUL = "faithful", "partly", "unfaithful"

FAITHFULNESS_PROMPT = """You check whether a company document assistant's answer is supported by the sources it was given.

Sources the assistant was given:
{sources}

Question: {question}
Assistant answer: {answer}

List the factual claims in the answer (numbers, names, dates, codes, yes/no statements). A claim is supported only
if a source above states it; values must match exactly. Ignore citation markers like [1] and general wording.
- "faithful": every claim is supported.
- "partly": the main claim is supported, but at least one other claim is not.
- "unfaithful": the main claim is not supported by the sources.

Reply with JSON only, on one line, for example:
{{"verdict": "partly", "unsupported": ["the 6-month interval"]}}"""

_FAITH_VERDICTS = {FAITHFUL, PARTLY, UNFAITHFUL}


@dataclass(frozen=True)
class Faithfulness:
    verdict: str  # FAITHFUL | PARTLY | UNFAITHFUL | ERROR
    unsupported: tuple[str, ...] = ()


def parse_faithfulness(raw: str) -> Faithfulness:
    text = _THINK.sub("", raw)
    for candidate in re.findall(r"\{.*\}", text, re.DOTALL) + _JSON_OBJECT.findall(text):
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        verdict = str(data.get("verdict", "")).strip().lower()
        if verdict in _FAITH_VERDICTS:
            claims = data.get("unsupported") or []
            return Faithfulness(verdict, tuple(str(c) for c in claims) if isinstance(claims, list) else (str(claims),))
    return Faithfulness(ERROR, (f"unreadable judge reply: {raw.strip()[:200]}",))


class FaithfulnessJudge:
    def __init__(self, llm: ChatClient, max_tokens: int, retry_options: dict | None = None) -> None:
        self._llm = llm
        self._max_tokens = max_tokens
        self._retry_options = retry_options  # e.g. reasoning off: used once when the reply can't be read

    def check(self, question: str, evidence: list[str], answer: str) -> Faithfulness:
        if not evidence:
            return Faithfulness(ERROR, ("no sources recorded for this answer",))
        prompt = FAITHFULNESS_PROMPT.format(sources="\n\n".join(evidence), question=question, answer=answer)
        result = self._ask(prompt, {})
        if result.verdict == ERROR and self._retry_options:
            result = self._ask(prompt, self._retry_options)  # hidden reasoning used the whole budget: once more
        return result

    def _ask(self, prompt: str, options: dict) -> Faithfulness:
        raw = self._llm.chat([Message("user", prompt)], temperature=0, max_tokens=self._max_tokens, **options)
        return parse_faithfulness(raw)
