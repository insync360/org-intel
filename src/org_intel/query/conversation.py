"""M12: the parts of a chat that are not a document lookup.

ChatReplier: greetings, thanks and "what can you do / which documents do you have" get a short, friendly reply
without searching (the router sends them here). It knows only the list of documents the person may see, never their
contents; any company fact must come from search. If the message turns out to ask for one, the reply is the word
SEARCH and the question goes to normal search instead, so this route can never invent a fact.

Suggester: after an answer, up to N follow-up questions the same cited passages can answer, shown as chips.
Both are one small, fast model call (llm_light, reasoning off), cached like every other call.
"""

from collections import Counter
from dataclasses import dataclass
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


INTRO_PROMPT = """These documents are in a company knowledge base (latest revision of each, with a short summary):
{documents}

From these documents only, write:
- "site": what this collection is about, in at most 6 words (a company, plant, product family or topic NAMED in the
  documents, for example "Haas CNC machine manuals"). Never invent a company name.
- "about": one sentence of at most 20 words saying what people can ask about here.
- "questions": {n} short questions (under 15 words, ending with "?") that THESE documents answer, each about a
  different document where possible, naming the machine, part, procedure or document instead of saying "it".

Reply with JSON only: {{"site": "...", "about": "...", "questions": ["...", "..."]}}"""


@dataclass(frozen=True)
class Intro:
    """M12.1: what the Ask page opens with: a subtitle, one line about the documents, starter questions."""

    site: str
    about: str
    questions: list[str]
    documents: int

    def to_dict(self) -> dict[str, Any]:
        return {"site": self.site, "about": self.about, "questions": self.questions, "documents": self.documents}


def documents_text(documents: list[dict[str, Any]], summary_chars: int) -> str:
    lines = []
    for d in documents:
        summary = " ".join(str(d.get("summary") or "").split())[:summary_chars]
        lines.append(f"- {d.get('doc_no')} ({d.get('doc_type') or 'other'}): {d.get('title') or ''}. {summary}".rstrip())
    return "\n".join(lines)


def fallback_intro(documents: list[dict[str, Any]], limit: int) -> Intro:
    """No model (or it failed): plain questions built from the document numbers, always true to the documents."""
    questions = [f"What does {d.get('doc_no')} cover?" for d in documents[:limit] if d.get("doc_no")]
    about = f"Ask about the {len(documents)} document{'s' if len(documents) != 1 else ''} in the knowledge base."
    return Intro("", about, questions, len(documents))


def parse_intro(raw: str, documents: list[dict[str, Any]], limit: int) -> Intro:
    fallback = fallback_intro(documents, limit)
    text = strip_think(raw)
    data = find_json_object(text) or {}
    data = data if isinstance(data, dict) else {}
    site = " ".join(str(data.get("site") or "").split()).strip(" .")
    about = " ".join(str(data.get("about") or "").split())
    questions = parse_suggestions(text, "", limit)
    return Intro(site if len(site) <= 60 else "", about if 0 < len(about) <= 200 else fallback.about,
                 questions or fallback.questions, len(documents))


class IntroWriter:
    """One light model call per document set: the prompt holds the titles and summaries, so an upload or a removal
    gives a new prompt. The same set is answered from memory (and the model call is cached on disk anyway)."""

    def __init__(self, llm: ChatClient, limit: int, max_tokens: int, summary_chars: int,
                 request_options: dict[str, Any] | None = None) -> None:
        self._llm, self._limit, self._max_tokens = llm, limit, max_tokens
        self._summary_chars, self._options = summary_chars, dict(request_options or {})
        self._seen: dict[str, Intro] = {}

    def write(self, documents: list[dict[str, Any]]) -> Intro:
        if not documents:
            return Intro("", "", [], 0)
        prompt = INTRO_PROMPT.format(documents=documents_text(documents, self._summary_chars), n=self._limit)
        if prompt in self._seen:
            return self._seen[prompt]
        try:
            raw = self._llm.chat([Message("user", prompt)], temperature=0, max_tokens=self._max_tokens, **self._options)
        except Exception:  # noqa: BLE001 - the page must open even when the model is down (not remembered)
            return fallback_intro(documents, self._limit)
        intro = self._seen[prompt] = parse_intro(raw, documents, self._limit)
        if len(self._seen) > 50:
            self._seen.pop(next(iter(self._seen)))
        return intro
