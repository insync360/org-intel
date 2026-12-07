"""M12: the parts of a chat that are not a document lookup.

ChatReplier: greetings, thanks and "what can you do / which documents do you have" get a short, friendly reply
without searching (the router sends them here). It knows only the list of documents the person may see, never their
contents; any company fact must come from search. If the message turns out to ask for one, the reply is the word
SEARCH and the question goes to normal search instead, so this route can never invent a fact.

Suggester: after an answer, up to N follow-up questions the same cited passages can answer, shown as chips.
Both are one small, fast model call (llm_light, reasoning off), cached like every other call.
"""

from collections import Counter
from collections.abc import Callable
from typing import Any

from org_intel.clients.base import ChatClient, Message
from org_intel.clients.replies import find_json_object, strip_think
from org_intel.query.rewriter import Turn, format_history

SEARCH_INSTEAD = "SEARCH"

CHAT_PROMPT = """You are the assistant of a company knowledge base at {site}. People ask you about the company's
documents: SOPs, specifications, QC reports and supplier contracts. You answer from those documents with numbered
sources, count and compare facts across them (for example defects per month, contracts without a warranty), and
follow up on earlier answers in the same chat.

This person may see these documents (latest revisions):
{catalog}

Rules:
- Reply briefly (at most 4 sentences), warmly, in plain text.
- You may greet, thank, explain what you can do, list which documents or kinds of documents exist, and suggest
  two example questions taken from the documents above.
- NEVER state a fact about parts, machines, suppliers, contracts, numbers, dates or procedures, even if you think
  you know it. If the message asks for any such fact, reply with exactly: {search}

Conversation so far:
{history}

Message: {question}"""


def catalog_text(documents: list[dict[str, Any]], max_docs: int) -> str:
    """'12 documents: 6 SOPs, ...' then one line per document (doc number and title)."""
    if not documents:
        return "(no documents yet)"
    kinds = Counter(str(d.get("doc_type") or "other") for d in documents)
    head = f"{len(documents)} documents: " + ", ".join(f"{n} {k}" for k, n in kinds.most_common())
    lines = [f"- {d.get('doc_no')}: {d.get('title')}" for d in documents[:max_docs]]
    more = [f"- ... and {len(documents) - max_docs} more"] if len(documents) > max_docs else []
    return "\n".join([head, *lines, *more])


class ChatReplier:
    def __init__(self, llm: ChatClient, catalog: Callable[[list[str]], str], site: str, max_tokens: int,
                 request_options: dict[str, Any] | None = None, max_answer_chars: int = 600) -> None:
        self._llm, self._catalog, self._site = llm, catalog, site
        self._max_tokens, self._options, self._max_answer_chars = max_tokens, dict(request_options or {}), max_answer_chars

    def reply(self, question: str, history: list[Turn], levels: list[str]) -> str | None:
        """A short reply, or None: the message needs a document search after all."""
        prompt = CHAT_PROMPT.format(site=self._site or "this company", catalog=self._catalog(levels), search=SEARCH_INSTEAD,
                                    history=format_history(history, self._max_answer_chars) or "(none)", question=question)
        raw = strip_think(self._llm.chat([Message("user", prompt)], temperature=0.3, max_tokens=self._max_tokens,
                                         **self._options))
        text = raw.strip().strip('"').strip()
        if not text or SEARCH_INSTEAD in text.split()[:3] or text.upper().startswith(SEARCH_INSTEAD):
            return None
        return text


SUGGEST_PROMPT = """An employee asked a question and got this answer from the company documents.
Suggest up to {n} short follow-up questions they might ask next that THE SOURCES BELOW CAN ANSWER. Each question
must stand on its own (name the part, supplier or document instead of saying "it"), be under 15 words, end with
"?", and not repeat the original question.

Question: {question}
Answer: {answer}

Sources:
{sources}

Reply with JSON only: {{"questions": ["...", "..."]}}"""


def parse_suggestions(raw: str, question: str, limit: int) -> list[str]:
    data = find_json_object(raw) or {}
    found = data.get("questions") if isinstance(data, dict) else None
    out: list[str] = []
    for q in found if isinstance(found, list) else []:
        q = " ".join(str(q).split())
        if 8 <= len(q) <= 150 and q.endswith("?") and q.lower() != question.lower().strip() and q not in out:
            out.append(q)
    return out[:limit]


class Suggester:
    def __init__(self, llm: ChatClient, limit: int, max_tokens: int, max_source_chars: int,
                 request_options: dict[str, Any] | None = None) -> None:
        self._llm, self._limit, self._max_tokens = llm, limit, max_tokens
        self._max_source_chars, self._options = max_source_chars, dict(request_options or {})

    def suggest(self, question: str, answer: str, evidence: list[str]) -> list[str]:
        if not evidence:
            return []
        sources = "\n\n".join(evidence)[: self._max_source_chars]
        prompt = SUGGEST_PROMPT.format(n=self._limit, question=question, answer=answer, sources=sources)
        try:
            raw = self._llm.chat([Message("user", prompt)], temperature=0, max_tokens=self._max_tokens, **self._options)
        except Exception:  # noqa: BLE001 - suggestions are a nicety: never fail an answer because of them
            return []
        return parse_suggestions(raw, question, self._limit)
