"""The SQL route (M6): question -> SQL over the extracted facts -> safe run -> answer from the rows.

Three layers keep a generated query harmless:
1. `sql_guard()` (here): one SELECT/WITH statement, no write keywords, no session-changing functions.
2. Postgres runs it in a READ ONLY transaction with a statement timeout (stores/postgres_store.py).
3. It runs as the role `kb_reader`, and row-level security hides rows above the user's access level.

If any step can't produce a trustworthy answer, the route returns `answer=None` with a reason, and the
pipeline falls back to normal search. The route never says "not found" on its own.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from org_intel.clients.base import ChatClient, Message
from org_intel.clients.replies import find_json_object, strip_think
from org_intel.config.client_config import ClientConfig, StructuredConfig
from org_intel.query.trace import GUARDED, ROWS_FOUND, SQL_WRITTEN, NoTrace, TraceListener
from org_intel.stores.postgres_store import QueryResult

SOURCES_COLUMN = "sources"
NOT_FOUND = "NOT_FOUND"

# Why the route handed the question back to normal search
NO_SQL = "no_sql"  # the SQL writer said the tables can't answer
REJECTED = "rejected"  # the guard refused the SQL
DB_ERROR = "db_error"  # Postgres refused it (syntax, timeout, ...) even after a repair attempt
NO_ROWS = "no_rows"  # the query found nothing
NO_SOURCES = "no_sources"  # the rows don't name a document the user may see
LLM_NOT_FOUND = "llm_not_found"  # the answer step said the rows don't answer the question

SQL_PROMPT = """You write one PostgreSQL query that answers a question from the tables below.
The tables hold facts extracted from company documents. Rows are already limited to what this user
may see and to the latest revision of each document.

Tables:
{tables}

Rules:
- Exactly one SELECT statement (WITH ... SELECT is fine). No semicolons, no comments, nothing that writes.
- Always return a text column named "sources": the source file(s) of the rows used.
  With aggregates use string_agg(DISTINCT source, ', ') AS sources; for plain rows use source AS sources.
- Return the columns that explain the answer too (e.g. the count per month for a trend, the supplier name
  for a contract), not only a final number.
- A total over several periods: also return the value for each period (one row per period, in order), so the
  answer can show the breakdown; the total can be a window function, e.g. sum(x) OVER () AS total.
- A trend: one row per period, in time order.
- Text values may differ in case or spelling: prefer ILIKE '%...%' unless the exact value is listed above.
- A month column holds text 'YYYY-MM': compare as text, e.g. period BETWEEN '2026-01' AND '2026-06'.
- If these tables cannot answer the question, reply {{"sql": null}}.

Question: {question}

Reply with JSON only: {{"sql": "SELECT ..."}}"""

REPAIR_PROMPT = """{previous}

Your query failed with this database error:
{error}

Write a corrected query. Reply with JSON only: {{"sql": "SELECT ..."}}"""

ANSWER_PROMPT = """Answer the question using only the query result below. The result comes from a database of facts
extracted from company documents (the documents are cited separately).

Question: {question}

Query: {sql}

Result ({n} rows{more}):
{table}

Rules:
- Answer in 1-3 sentences. Give the numbers, names and dates that answer the question.
- If the result has one value per period and the question asks for a total, give the total and the values per period.
- A range, minimum, maximum or total must use only the rows of the period the question or sentence talks about.
  Check every number you write against the rows above.
- For yes/no questions start with "Yes" or "No". A false value or an empty field means the document has no such clause.
- Don't mention SQL, queries, tables or the database.
- If the result does not answer the question, reply exactly: {not_found}"""

# ---------- the guard ----------

_STRING = re.compile(r"'(?:[^']|'')*'")
_FORBIDDEN_WORDS = re.compile(
    r"\b(insert|update|delete|merge|drop|alter|create|truncate|grant|revoke|copy|call|do|set|reset|execute|"
    r"prepare|deallocate|listen|notify|unlisten|vacuum|analyze|cluster|reindex|lock|refresh|comment|security|"
    r"into|begin|commit|rollback|savepoint|release|discard|import|load)\b", re.IGNORECASE)
_FORBIDDEN_FUNCTIONS = re.compile(
    r"\b(set_config|pg_\w+|dblink\w*|lo_\w+|query_to_xml\w*|table_to_xml\w*|cursor_to_xml\w*|txid_\w+|"
    r"current_setting|version)\s*\(", re.IGNORECASE)
_FORBIDDEN_TOKENS = (";", "--", "/*", "*/", "$$", "\\")


class SqlRejected(ValueError):
    """The generated SQL is not a single harmless SELECT."""


def sql_guard(query: str) -> str:
    """Return the query (trimmed, trailing ';' removed) if it is one harmless SELECT; raise SqlRejected if not."""
    text = query.strip().rstrip(";").strip()
    masked = _STRING.sub("''", text)  # look at the SQL, not inside string literals
    if not text:
        raise SqlRejected("empty query")
    if not re.match(r"^(select|with)\b", masked, re.IGNORECASE):
        raise SqlRejected("must start with SELECT or WITH")
    if masked.count("'") % 2:
        raise SqlRejected("unbalanced quote")
    for token in _FORBIDDEN_TOKENS:
        if token in masked:
            raise SqlRejected(f"forbidden token {token!r}")
    if re.search(r"\bu&", masked, re.IGNORECASE) or '"' in masked:
        raise SqlRejected("quoted or escaped identifiers are not allowed")
    if m := _FORBIDDEN_WORDS.search(masked):
        raise SqlRejected(f"forbidden keyword {m.group(1).upper()}")
    if m := _FORBIDDEN_FUNCTIONS.search(masked):
        raise SqlRejected(f"forbidden function {m.group(1)}")
    return text


def parse_sql_reply(raw: str) -> str | None:
    """The SQL in the writer's reply: {"sql": "..."} (or a ```sql block). None = "tables can't answer"."""
    data = find_json_object(raw)
    if data is not None:
        value = data.get("sql")
        return str(value).strip() if value else None
    fenced = re.search(r"```sql\s*(.*?)```", strip_think(raw), re.DOTALL | re.IGNORECASE)
    return fenced.group(1).strip() if fenced else None


# ---------- prompts ----------

def describe_tables(tables: dict[str, StructuredConfig], values: dict[tuple[str, str], list[str]]) -> str:
    """Schema for the SQL writer: columns with type and meaning, plus the real values of text columns."""
    blocks = []
    for cfg in tables.values():
        lines = [f"{cfg.table}: {cfg.description}"]
        for name, col in cfg.columns.items():
            line = f"  - {name} ({col.type}): {col.description}"
            if known := values.get((cfg.table, name)):
                line += f". Values: {', '.join(known)}"
            lines.append(line)
        lines += ["  - source (text): file name of the document the row came from",
                  "  - doc_no (text): document number", "  - date (text): the document's effective date, YYYY-MM-DD"]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def tables_in(query: str, tables: dict[str, StructuredConfig]) -> list[str]:
    """Which configured tables a query reads (for the route panel: "Chose the contracts table")."""
    return [name for name in tables if re.search(r"\b" + re.escape(name) + r"\b", query, re.IGNORECASE)]


def format_rows(result: QueryResult) -> str:
    lines = [" | ".join(result.columns)]
    lines += [" | ".join("" if v is None else str(v) for v in row) for row in result.rows]
    return "\n".join(lines)


def sources_in(result: QueryResult) -> list[str]:
    """Distinct source files named in the `sources` column, in order of appearance."""
    if SOURCES_COLUMN not in result.columns:
        return []
    i = result.columns.index(SOURCES_COLUMN)
    found: list[str] = []
    for row in result.rows:
        for part in str(row[i] or "").split(","):
            name = part.strip()
            if name and name not in found:
                found.append(name)
    return found


# ---------- the route ----------

class SqlStore(Protocol):
    def tables(self) -> dict[str, StructuredConfig]: ...

    def run_readonly(self, query: str, access_levels: list[str], latest_only: bool, timeout_ms: int,
                     max_rows: int) -> QueryResult: ...

    def distinct_values(self, table: str, column: str, access_levels: list[str], latest_only: bool,
                        limit: int) -> list[str]: ...

    def describe_sources(self, sources: list[str], access_levels: list[str],
                         latest_only: bool) -> list[dict[str, str]]: ...


@dataclass
class SqlOutcome:
    answer: str | None  # None = hand the question to normal search
    reason: str = ""  # why it fell back (NO_SQL, REJECTED, ...)
    sql: str | None = None
    result: QueryResult | None = None
    sources: list[dict[str, str]] = field(default_factory=list)  # source, doc_no, version, title (visible only)
    attempts: int = 0
    detail: str = ""  # guard / database error text, for debugging

    def debug(self) -> dict[str, Any]:
        rows = [list(map(str, r)) for r in self.result.rows] if self.result else []
        return {"sql": self.sql, "sql_reason": self.reason, "sql_attempts": self.attempts, "sql_detail": self.detail,
                "sql_columns": self.result.columns if self.result else [], "sql_rows": rows}


class SqlRoute:
    def __init__(self, llm: ChatClient, store: SqlStore, config: ClientConfig) -> None:
        self._llm = llm
        self._store = store
        self._routing = config.routing
        self._latest_only = config.retrieval.latest_only

    def answer(self, question: str, levels: list[str], trace: TraceListener | None = None) -> SqlOutcome:
        trace = trace or NoTrace()
        prompt = SQL_PROMPT.format(tables=describe_tables(self._store.tables(), self._values(levels)), question=question)
        outcome = SqlOutcome(None)
        messages = [Message("user", prompt)]
        for attempt in range(1, self._routing.sql_repair_attempts + 2):
            outcome.attempts = attempt
            raw = self._chat(messages, self._routing.sql_max_tokens)
            outcome.sql = parse_sql_reply(raw)
            trace.emit(SQL_WRITTEN, sql=outcome.sql, attempt=attempt, tables=tables_in(outcome.sql or "", self._store.tables()),
                       reason=NO_SQL if outcome.sql is None else "")
            if outcome.sql is None:
                outcome.reason = NO_SQL
                return outcome
            try:
                query = sql_guard(outcome.sql)
            except SqlRejected as exc:
                outcome.reason, outcome.detail = REJECTED, str(exc)
                trace.emit(GUARDED, ok=False, reason=str(exc))
                return outcome  # never "repair" a query the guard refused
            trace.emit(GUARDED, ok=True, reason="")
            try:
                outcome.result = self._store.run_readonly(query, levels, self._latest_only,
                                                          self._routing.statement_timeout_ms, self._routing.max_rows)
                r = outcome.result
                trace.emit(ROWS_FOUND, ok=True, count=len(r.rows), columns=r.columns,
                           rows=[["" if v is None else str(v) for v in row] for row in r.rows], truncated=r.truncated)
                break
            except Exception as exc:  # noqa: BLE001 - any database error: try to repair, then fall back
                outcome.reason, outcome.detail = DB_ERROR, f"{type(exc).__name__}: {exc}"[:300]
                trace.emit(ROWS_FOUND, ok=False, count=0, error=outcome.detail, retry=attempt <= self._routing.sql_repair_attempts)
                messages = [Message("user", REPAIR_PROMPT.format(previous=prompt + f"\n\nYour query: {query}",
                                                                 error=outcome.detail))]
        else:
            return outcome
        return self._answer_from_rows(question, levels, outcome)

    def _answer_from_rows(self, question: str, levels: list[str], outcome: SqlOutcome) -> SqlOutcome:
        result = outcome.result
        assert result is not None
        if not result.rows:
            outcome.reason = NO_ROWS
            return outcome
        named = sources_in(result)
        outcome.sources = self._store.describe_sources(named, levels, self._latest_only) if named else []
        if not outcome.sources:
            outcome.reason = NO_SOURCES  # no sources column, NULLs only (e.g. SUM over nothing), or unknown files
            return outcome
        more = ", more not shown" if result.truncated else ""
        prompt = ANSWER_PROMPT.format(question=question, sql=outcome.sql, n=len(result.rows), more=more,
                                      table=format_rows(result), not_found=NOT_FOUND)
        text = " ".join(strip_think(self._chat([Message("user", prompt)], self._routing.sql_max_tokens)).split())
        if not text or NOT_FOUND in text:
            outcome.reason = LLM_NOT_FOUND
            return outcome
        outcome.answer, outcome.reason = text, ""
        return outcome

    def _values(self, levels: list[str]) -> dict[tuple[str, str], list[str]]:
        values = {}
        for cfg in self._store.tables().values():
            for name, col in cfg.columns.items():
                if col.type == "text":
                    values[(cfg.table, name)] = self._store.distinct_values(
                        cfg.table, name, levels, self._latest_only, self._routing.max_distinct_values)
        return values

    def _chat(self, messages: list[Message], max_tokens: int) -> str:
        return self._llm.chat(messages, temperature=0, max_tokens=max_tokens)
