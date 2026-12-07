"""Pick the route for a question (M6): SQL over the extracted facts, the document summaries, or normal search.

One small LLM call. Anything unclear goes to normal search: the router can only add a route, never
block one, and every other route falls back to normal search when it can't answer.
"""

from org_intel.clients.base import ChatClient, Message
from org_intel.clients.replies import find_json_object, strip_think
from org_intel.config.client_config import StructuredConfig

SQL, SUMMARY, SEARCH, CHAT = "sql", "summary", "search", "chat"
ROUTES = (SQL, SUMMARY, SEARCH)

ROUTER_PROMPT = """You route questions about a company's documents to the best tool.

Tools:
- "sql": database tables of facts extracted from the documents. Use it for counting, totals, sums,
  averages, maximum/minimum, rankings, trends of numbers over time, comparing values across many
  documents, and questions about what is missing or absent ("which ... have no ...", "does ... include ...")
  when the tables hold that information. Also use it for a property stored in a table column (e.g. a contract's
  renewal, warranty, notice period or dates), even when the row is named indirectly, such as "the supplier of
  part X" (look at what each supplier supplies). Tables:
{tables}
- "summary": one short summary per document. Use it for broad theme or overview questions
  ("main issues", "what happened in a quarter") that are not about exact numbers.
- "search": search the document text. Use it for everything else: what a procedure, specification or
  clause says, single facts, definitions, reasons, who/when/how.
{chat}
Question: {question}

Reply with JSON only: {{"route": {choices}}}"""

# M12: only in the prompt when the chat route is on, so the M6 prompt (and its cached replies) stay unchanged when off.
CHAT_TOOL = """- "chat": no document lookup at all: greetings, thanks, small talk, and questions about this assistant
  itself ("what can you do?", "which documents do you have?", "how do I use this?"). Any question about the
  company, its parts, processes, suppliers, contracts or numbers is NOT chat.
"""


def describe_tables(tables: dict[str, StructuredConfig]) -> str:
    lines = []
    for cfg in tables.values():
        columns = ", ".join(cfg.columns)
        lines.append(f"  * {cfg.table}: {cfg.description} (columns: {columns})")
    return "\n".join(lines) or "  (no tables)"


def parse_route(raw: str, allowed: tuple[str, ...] = ROUTES) -> str:
    """The route in the reply; SEARCH if the reply is unreadable or names an unknown route."""
    data = find_json_object(raw)
    route = str(data.get("route", "")).strip().lower() if data else strip_think(raw).strip().strip('"').lower()
    return route if route in allowed else SEARCH


class Router:
    def __init__(self, llm: ChatClient, tables: dict[str, StructuredConfig], max_tokens: int, chat: bool = False) -> None:
        self._llm = llm
        self._tables = tables
        self._max_tokens = max_tokens
        self._chat = chat  # M12: offer the "chat" route

    def route(self, question: str) -> str:
        allowed = ROUTES if self._tables else (SUMMARY, SEARCH)  # no tables configured: SQL is impossible
        if self._chat:
            allowed = (*allowed, CHAT)
        choices = " | ".join(f'"{r}"' for r in (*ROUTES, *((CHAT,) if self._chat else ())))
        prompt = ROUTER_PROMPT.format(tables=describe_tables(self._tables), question=question,
                                      chat=CHAT_TOOL if self._chat else "", choices=choices)
        raw = self._llm.chat([Message("user", prompt)], temperature=0, max_tokens=self._max_tokens)
        return parse_route(raw, allowed)
