"""The SQL route (M6) with fakes: the guard, reply parsing, the router, and every fallback reason."""

import re
from pathlib import Path

import pytest

from org_intel.clients.base import Message
from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.query.router import SEARCH, SQL, SUMMARY, Router, parse_route
from org_intel.query.sql_route import (
    DB_ERROR,
    LLM_NOT_FOUND,
    NO_ROWS,
    NO_SOURCES,
    NO_SQL,
    REJECTED,
    SqlRejected,
    SqlRoute,
    parse_sql_reply,
    sources_in,
    sql_guard,
)
from org_intel.stores.postgres_store import QueryResult

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config() -> ClientConfig:
    return load_client_config(ROOT / "config" / "client.yaml")


# --- the guard -------------------------------------------------------------------------

@pytest.mark.parametrize("query", [
    "SELECT supplier, source AS sources FROM contracts WHERE has_warranty_clause = false",
    "select sum(defect_count) from defects where period between '2026-01' and '2026-06';",
    "WITH m AS (SELECT period, sum(defect_count) AS n FROM defects GROUP BY period) SELECT * FROM m",
    "SELECT supplier FROM contracts WHERE supplies ILIKE '%drop table; -- update%'",  # words inside a string are fine
    "SELECT version, date, doc_no FROM contracts ORDER BY date OFFSET 1",
])
def test_guard_accepts_one_select(query: str) -> None:
    assert sql_guard(query) == query.strip().rstrip(";")


@pytest.mark.parametrize(("query", "why"), [
    ("", "empty"),
    ("DELETE FROM contracts", "must start with SELECT"),
    ("SELECT 1; DROP TABLE contracts", "forbidden token ';'"),
    ("SELECT 1 -- comment", "forbidden token '--'"),
    ("SELECT /* x */ 1", "forbidden token '/*'"),
    ("WITH x AS (DELETE FROM contracts RETURNING *) SELECT * FROM x", "forbidden keyword DELETE"),
    ("SELECT * INTO copy_of_contracts FROM contracts", "forbidden keyword INTO"),
    ("SELECT set_config('role', 'orgintel', true)", "forbidden function set_config"),
    ("SELECT current_setting('kb.access_levels')", "forbidden function current_setting"),
    ("SELECT pg_sleep(10)", "forbidden function pg_sleep"),
    ("SELECT pg_read_file('/etc/passwd')", "forbidden function pg_read_file"),
    ('SELECT "set_config"(\'role\', \'x\', true)', "quoted or escaped identifiers"),
    ("SELECT U&'\\0041'", "quoted or escaped identifiers"),
    ("SELECT 'it''s' , 'unclosed", "unbalanced quote"),
    ("SELECT $$x$$", "forbidden token '$$'"),
])
def test_guard_rejects(query: str, why: str) -> None:
    with pytest.raises(SqlRejected, match=re.escape(why)):
        sql_guard(query)


def test_parse_sql_reply() -> None:
    assert parse_sql_reply('{"sql": "SELECT 1"}') == "SELECT 1"
    assert parse_sql_reply('{"sql": null}') is None
    assert parse_sql_reply("<think>x</think>```sql\nSELECT 2\n```") == "SELECT 2"
    assert parse_sql_reply("I cannot help.") is None


def test_sources_in() -> None:
    result = QueryResult(["n", "sources"], [(1, "A.pdf, B.pdf"), (2, "B.pdf"), (3, None)], False)
    assert sources_in(result) == ["A.pdf", "B.pdf"]
    assert sources_in(QueryResult(["n"], [(1,)], False)) == []


# --- the router ------------------------------------------------------------------------

class FakeLLM:
    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def chat(self, messages: list[Message], **options: object) -> str:
        self.prompts.append(messages[0].content)
        return self.replies.pop(0)


def test_parse_route() -> None:
    assert parse_route('{"route": "sql"}') == SQL
    assert parse_route('```json\n{"route": "Summary"}\n```') == SUMMARY
    assert parse_route('{"route": "graph"}') == SEARCH  # unknown route: safe default
    assert parse_route("no idea") == SEARCH
    assert parse_route('"search"') == SEARCH
    assert parse_route('{"route": "sql"}', allowed=("summary", "search")) == SEARCH


def test_router_prompt_lists_tables(config: ClientConfig) -> None:
    llm = FakeLLM('{"route": "sql"}')
    tables = {s.table: s for s in config.structured_types().values()}
    assert Router(llm, tables, 99).route("How many leaks in 2026?") == SQL
    assert "defects: One row per machine" in llm.prompts[0] and "contracts: One row per supplier" in llm.prompts[0]


def test_router_without_tables_never_picks_sql() -> None:
    assert Router(FakeLLM('{"route": "sql"}'), {}, 99).route("How many?") == SEARCH


# --- the route with a fake store ------------------------------------------------------

class FakeStore:
    def __init__(self, config: ClientConfig, result: QueryResult | Exception | list) -> None:
        self._tables = {s.table: s for s in config.structured_types().values()}
        self.results = result if isinstance(result, list) else [result]
        self.queries: list[tuple[str, list[str]]] = []

    def tables(self):
        return self._tables

    def run_readonly(self, query, access_levels, latest_only, timeout_ms, max_rows):
        self.queries.append((query, access_levels))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def distinct_values(self, table, column, access_levels, latest_only, limit):
        return {"machine": ["BRAZE-02", "CNC-07"], "supplier": ["Nordseal GmbH"]}.get(column, [])

    def describe_sources(self, sources, access_levels, latest_only):
        known = {"QC-2026-10.pdf": "QC-2026-10", "QC-2026-11.pdf": "QC-2026-11"}
        return [{"source": s, "doc_no": known[s], "version": "1", "title": "QC", "summary": ""} for s in sources if s in known]


LEAKS = QueryResult(["total", "sources"], [(27, "QC-2026-10.pdf, QC-2026-11.pdf")], False)
LEVELS = ["public", "internal"]


def test_route_answers_from_rows(config: ClientConfig) -> None:
    llm = FakeLLM('{"sql": "SELECT sum(defect_count) AS total, string_agg(DISTINCT source, \', \') AS sources '
                  'FROM defects WHERE machine = \'BRAZE-02\'"}', "BRAZE-02 had 27 leak defects.")
    store = FakeStore(config, LEAKS)
    outcome = SqlRoute(llm, store, config).answer("How many leaks on BRAZE-02?", LEVELS)

    assert outcome.answer == "BRAZE-02 had 27 leak defects." and outcome.reason == ""
    assert [s["source"] for s in outcome.sources] == ["QC-2026-10.pdf", "QC-2026-11.pdf"]
    assert store.queries[0][1] == LEVELS  # the user's levels go to Postgres (row-level security)
    assert "Values: BRAZE-02, CNC-07" in llm.prompts[0]  # real values help the WHERE clause match
    assert "total | sources\n27 | QC-2026-10.pdf, QC-2026-11.pdf" in llm.prompts[1]


@pytest.mark.parametrize(("replies", "result", "reason"), [
    (['{"sql": null}'], LEAKS, NO_SQL),
    (['{"sql": "DELETE FROM defects"}'], LEAKS, REJECTED),
    (['{"sql": "SELECT 1 AS sources"}'], QueryResult(["sources"], [], False), NO_ROWS),
    (['{"sql": "SELECT sum(defect_count) AS n FROM defects"}'], QueryResult(["n"], [(5,)], False), NO_SOURCES),
    (['{"sql": "SELECT NULL AS n, NULL AS sources"}'], QueryResult(["n", "sources"], [(None, None)], False), NO_SOURCES),
    (['{"sql": "SELECT \'secret.pdf\' AS sources"}'], QueryResult(["sources"], [("secret.pdf",)], False), NO_SOURCES),
    (['{"sql": "SELECT 1 AS n, source AS sources FROM defects"}', "NOT_FOUND"], LEAKS, LLM_NOT_FOUND),
])
def test_route_falls_back(config: ClientConfig, replies: list[str], result, reason: str) -> None:
    outcome = SqlRoute(FakeLLM(*replies), FakeStore(config, result), config).answer("q?", LEVELS)
    assert outcome.answer is None and outcome.reason == reason


def test_database_error_gets_one_repair_attempt(config: ClientConfig) -> None:
    llm = FakeLLM('{"sql": "SELECT totl FROM defects"}', '{"sql": "SELECT 27 AS total, \'QC-2026-10.pdf\' AS sources"}',
                  "27.")
    store = FakeStore(config, [RuntimeError('column "totl" does not exist'), LEAKS])
    outcome = SqlRoute(llm, store, config).answer("q?", LEVELS)
    assert outcome.answer == "27." and outcome.attempts == 2
    assert 'column "totl" does not exist' in llm.prompts[1]


def test_database_error_twice_falls_back(config: ClientConfig) -> None:
    llm = FakeLLM('{"sql": "SELECT a FROM defects"}', '{"sql": "SELECT b FROM defects"}')
    store = FakeStore(config, [RuntimeError("bad a"), RuntimeError("bad b")])
    outcome = SqlRoute(llm, store, config).answer("q?", LEVELS)
    assert outcome.answer is None and outcome.reason == DB_ERROR and "bad b" in outcome.detail


# --- M8: the live trace -----------------------------------------------------------------------------

def test_trace_reports_sql_guard_and_rows(config: ClientConfig) -> None:
    from org_intel.query.trace import RecordingTrace
    llm = FakeLLM('{"sql": "SELECT sum(defect_count) AS total, string_agg(DISTINCT source, \', \') AS sources '
                  'FROM defects"}', "27.")
    trace = RecordingTrace()
    SqlRoute(llm, FakeStore(config, LEAKS), config).answer("How many leaks?", LEVELS, trace)

    assert trace.steps == ["sql_written", "guarded", "rows_found"]
    assert trace.last("sql_written")["tables"] == ["defects"] and trace.last("sql_written")["sql"].startswith("SELECT")
    assert trace.last("guarded") == {"ok": True, "reason": ""}
    rows = trace.last("rows_found")
    assert rows["count"] == 1 and rows["columns"] == ["total", "sources"] and rows["rows"] == [["27", "QC-2026-10.pdf, QC-2026-11.pdf"]]


def test_trace_reports_a_refused_query(config: ClientConfig) -> None:
    from org_intel.query.trace import RecordingTrace
    trace = RecordingTrace()
    SqlRoute(FakeLLM('{"sql": "DELETE FROM defects"}'), FakeStore(config, LEAKS), config).answer("q?", LEVELS, trace)
    assert trace.steps == ["sql_written", "guarded"]
    assert trace.last("guarded")["ok"] is False and "SELECT" in trace.last("guarded")["reason"]


def test_trace_reports_a_database_error_and_the_repair(config: ClientConfig) -> None:
    from org_intel.query.trace import RecordingTrace
    llm = FakeLLM('{"sql": "SELECT totl FROM defects"}', '{"sql": "SELECT 27 AS total, \'QC-2026-10.pdf\' AS sources"}', "27.")
    trace = RecordingTrace()
    SqlRoute(llm, FakeStore(config, [RuntimeError("no column totl"), LEAKS]), config).answer("q?", LEVELS, trace)
    assert trace.steps == ["sql_written", "guarded", "rows_found", "sql_written", "guarded", "rows_found"]
    first_rows = trace.events[2].detail
    assert first_rows["ok"] is False and first_rows["retry"] is True and "totl" in first_rows["error"]
    assert trace.events[3].detail["attempt"] == 2
