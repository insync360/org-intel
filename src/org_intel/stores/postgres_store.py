"""Postgres: the structured facts extracted at ingestion (M6) and one row per document with its summary.

Tables come from config (`doc_types.<type>.structured`), so a new client gets new tables with no code change.
Every row carries the same metadata as the Milvus chunks (source, doc_no, ..., is_latest, access_level).

Two ways in:
- Ingestion writes as the app's login role (`kb_app`, M8: not a superuser; it owns the schema and tables).
- Questions run generated SQL through `run_readonly()`: a read-only transaction, switched to the role
  `kb_reader`, with a time limit. Row-level security (RLS) on every table hides rows above the caller's
  access level and old revisions. The rule lives in the database, so the SQL the LLM writes can't skip it.
"""

from dataclasses import dataclass
from typing import Any, Protocol

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from org_intel.config.client_config import METADATA_COLUMNS, ClientConfig, StructuredConfig
from org_intel.config.settings import Settings
from org_intel.ingestion.graph_links import LINK_COLUMNS
from org_intel.ingestion.models import Document

DOCUMENTS_TABLE = "documents"
LINKS_TABLE = "doc_links"  # M12.1: entities and links the model found in any document (the graph)
_SQL_TYPES = {"text": "text", "int": "bigint", "bool": "boolean", "month": "text", "date": "date"}
_METADATA_SQL = {"is_latest": "boolean"}  # every other metadata column is text
# Settings the RLS policy reads; set per transaction by run_readonly()
_LEVELS_SETTING, _LATEST_SETTING = "kb.access_levels", "kb.latest_only"


@dataclass(frozen=True)
class QueryResult:
    columns: list[str]
    rows: list[tuple[Any, ...]]
    truncated: bool  # more rows existed than max_rows


class SchemaMismatchError(RuntimeError):
    """A table exists with other columns than the config says (config changed): run ingest --rebuild."""


class SetupNeededError(RuntimeError):
    """The database roles are missing (the app can't create roles itself): run ./dev.ps1 db-setup."""


class StructuredStore(Protocol):
    def ensure_schema(self) -> None: ...
    def file_hash_of(self, source: str) -> str | None: ...
    def replace_document(self, doc: Document, summary: str, table: str | None, rows: list[dict[str, Any]],
                         links: list[dict[str, Any]] | None = None) -> None: ...
    def set_latest(self, doc_no: str, latest_source: str) -> int: ...
    def delete_document(self, source: str) -> None: ...
    def count(self, table: str) -> int: ...


class PostgresStore:
    def __init__(self, conninfo: str, schema: str, reader_role: str, config: ClientConfig) -> None:
        self._conninfo = conninfo
        self._schema = schema
        self._reader = reader_role
        self._tables: dict[str, StructuredConfig] = {s.table: s for s in config.structured_types().values()}

    # ---------- schema ----------

    def ensure_schema(self) -> None:
        """Create the schema, tables, reader role and RLS policies if missing (safe to run every time)."""
        with self._connect() as conn:
            conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(self._id(self._schema)))
            self._create_reader(conn)  # before the tables: their policies name the role
            self._create_table(conn, DOCUMENTS_TABLE, {"title": "text", "file_hash": "text", "summary": "text"})
            self._create_table(conn, LINKS_TABLE, {c: "text" for c in LINK_COLUMNS})
            for name, cfg in self._tables.items():
                self._create_table(conn, name, {c: _SQL_TYPES[col.type] for c, col in cfg.columns.items()})
            conn.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
                self._id(self._schema), self._id(self._reader)))

    def drop(self) -> None:
        """Delete everything this store holds (ingest --rebuild)."""
        with self._connect() as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(self._id(self._schema)))

    def _create_table(self, conn: psycopg.Connection, name: str, columns: dict[str, str]) -> None:
        all_columns = {c: _METADATA_SQL.get(c, "text") for c in METADATA_COLUMNS} | columns
        definitions = [sql.SQL("{} {}").format(sql.Identifier(c), sql.SQL(t)) for c, t in all_columns.items()]
        if name == DOCUMENTS_TABLE:
            definitions[0] = sql.SQL("source text PRIMARY KEY")
        conn.execute(sql.SQL("CREATE TABLE IF NOT EXISTS {} ({})").format(self._table(name), sql.SQL(", ").join(definitions)))
        self._check_columns(conn, name, list(all_columns))
        conn.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(self._table(name)))
        conn.execute(sql.SQL("DROP POLICY IF EXISTS kb_read ON {}").format(self._table(name)))
        conn.execute(sql.SQL(
            "CREATE POLICY kb_read ON {table} FOR SELECT TO {role} USING ("
            "access_level = ANY (string_to_array(current_setting({levels}, true), ',')) "
            "AND (is_latest OR current_setting({latest}, true) = 'off'))"
        ).format(table=self._table(name), role=self._id(self._reader),
                 levels=sql.Literal(_LEVELS_SETTING), latest=sql.Literal(_LATEST_SETTING)))

    def _check_columns(self, conn: psycopg.Connection, name: str, expected: list[str]) -> None:
        found = [r[0] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = %s AND table_name = %s "
            "ORDER BY ordinal_position", (self._schema, name))]
        if found != expected:
            raise SchemaMismatchError(f"table {self._schema}.{name} has columns {found}, config says {expected}: "
                                      "run ./dev.ps1 ingest --rebuild")

    def _create_reader(self, conn: psycopg.Connection) -> None:
        """The reader role is created by db-setup (as admin); here we only check the app may switch to it."""
        row = conn.execute("SELECT pg_has_role(current_user, oid, 'MEMBER') FROM pg_roles WHERE rolname = %s",
                           (self._reader,)).fetchone()
        if not row or not row[0]:
            raise SetupNeededError(f"role {self._reader} is missing or the app role is not a member of it: "
                                   "run ./dev.ps1 db-setup")
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(self._id(self._schema), self._id(self._reader)))

    # ---------- ingestion (as the table owner) ----------

    def file_hash_of(self, source: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(sql.SQL("SELECT file_hash FROM {} WHERE source = %s").format(self._table(DOCUMENTS_TABLE)),
                               (source,)).fetchone()
        return row[0] if row else None

    def replace_document(self, doc: Document, summary: str, table: str | None, rows: list[dict[str, Any]],
                         links: list[dict[str, Any]] | None = None) -> None:
        """Delete everything stored for this file, then write its document row, its fact rows and its graph links
        (one transaction)."""
        meta = _metadata(doc)
        with self._connect() as conn:
            for name in [DOCUMENTS_TABLE, LINKS_TABLE, *self._tables]:
                conn.execute(sql.SQL("DELETE FROM {} WHERE source = %s").format(self._table(name)), (doc.source,))
            self._insert(conn, DOCUMENTS_TABLE, [meta | {"title": doc.title, "file_hash": doc.file_hash, "summary": summary}])
            if table and rows:
                columns = list(self._tables[table].columns)
                self._insert(conn, table, [meta | {c: row.get(c) for c in columns} for row in rows])
            if links:
                self._insert(conn, LINKS_TABLE, [meta | {c: link.get(c) for c in LINK_COLUMNS} for link in links])

    def replace_links(self, source: str, links: list[dict[str, Any]]) -> int:
        """M12.1: write the graph links of a file already stored (the backfill), with its document row's metadata."""
        columns = list(METADATA_COLUMNS)
        with self._connect() as conn:
            row = conn.execute(sql.SQL("SELECT {} FROM {} WHERE source = %s").format(
                sql.SQL(", ").join(map(sql.Identifier, columns)), self._table(DOCUMENTS_TABLE)), (source,)).fetchone()
            if row is None:
                return 0
            meta = dict(zip(columns, row))
            conn.execute(sql.SQL("DELETE FROM {} WHERE source = %s").format(self._table(LINKS_TABLE)), (source,))
            if links:
                self._insert(conn, LINKS_TABLE, [meta | {c: link.get(c) for c in LINK_COLUMNS} for link in links])
        return len(links)

    def sources_without_links(self) -> list[str]:
        """M12.1: latest documents with no graph links yet (stored before the graph step existed). As the owner."""
        with self._connect() as conn:
            rows = conn.execute(sql.SQL(
                "SELECT d.source FROM {} d WHERE d.is_latest AND NOT EXISTS "
                "(SELECT 1 FROM {} l WHERE l.source = d.source) ORDER BY d.source").format(
                self._table(DOCUMENTS_TABLE), self._table(LINKS_TABLE))).fetchall()
        return [r[0] for r in rows]

    def sources_without_level(self, access_levels: list[str]) -> list[str]:
        """M12.1: files stored with no access level, or one the rules don't know. Nobody can see them (the reader role
        filters on the level), so they need reading again. Runs as the table owner, who sees every row."""
        with self._connect() as conn:
            rows = conn.execute(sql.SQL("SELECT source FROM {} WHERE access_level IS NULL OR NOT (access_level = ANY(%s)) "
                                        "ORDER BY source").format(self._table(DOCUMENTS_TABLE)), (access_levels,)).fetchall()
        return [str(r[0]) for r in rows]

    def delete_document(self, source: str) -> None:
        """Remove one file's document row and fact rows (scripts/remove_document.py; tests clean up with this)."""
        with self._connect() as conn:
            for name in [DOCUMENTS_TABLE, LINKS_TABLE, *self._tables]:
                conn.execute(sql.SQL("DELETE FROM {} WHERE source = %s").format(self._table(name)), (source,))

    def _insert(self, conn: psycopg.Connection, table: str, rows: list[dict[str, Any]]) -> None:
        columns = list(rows[0])
        statement = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            self._table(table), sql.SQL(", ").join(map(sql.Identifier, columns)),
            sql.SQL(", ").join(sql.Placeholder() * len(columns)))
        with conn.cursor() as cur:
            cur.executemany(statement, [tuple(r[c] for c in columns) for r in rows])

    def set_latest(self, doc_no: str, latest_source: str) -> int:
        """Flag `latest_source` as the latest revision of doc_no, the others not. Returns rows changed."""
        changed = 0
        with self._connect() as conn:
            for name in [DOCUMENTS_TABLE, LINKS_TABLE, *self._tables]:
                cur = conn.execute(sql.SQL(
                    "UPDATE {} SET is_latest = (source = %s) WHERE doc_no = %s AND is_latest IS DISTINCT FROM (source = %s)"
                ).format(self._table(name)), (latest_source, doc_no, latest_source))
                changed += cur.rowcount
        return changed

    def count(self, table: str) -> int:
        with self._connect() as conn:
            return conn.execute(sql.SQL("SELECT count(*) FROM {}").format(self._table(table))).fetchone()[0]

    # ---------- question time (as kb_reader, read-only, RLS applies) ----------

    def run_readonly(self, query: str, access_levels: list[str], latest_only: bool, timeout_ms: int,
                     max_rows: int) -> QueryResult:
        """Run one SELECT as the reader role. Postgres hides rows the caller may not see."""
        with self._connect(read_only=True) as conn, conn.cursor() as cur:
            self._enter_reader(cur, access_levels, latest_only, timeout_ms)
            cur.execute(query, prepare=False)
            columns = [d.name for d in cur.description or []]
            rows = cur.fetchmany(max_rows + 1)
        return QueryResult(columns, [tuple(r) for r in rows[:max_rows]], len(rows) > max_rows)

    def distinct_values(self, table: str, column: str, access_levels: list[str], latest_only: bool,
                        limit: int) -> list[str]:
        """Real values of a text column the caller may see (shown to the SQL writer so its WHERE matches)."""
        query = sql.SQL("SELECT DISTINCT {col} FROM {table} WHERE {col} IS NOT NULL ORDER BY 1 LIMIT {limit}").format(
            col=sql.Identifier(column), table=sql.Identifier(table), limit=sql.Literal(limit))
        with self._connect(read_only=True) as conn, conn.cursor() as cur:
            self._enter_reader(cur, access_levels, latest_only, timeout_ms=5000)
            cur.execute(query)
            return [str(r[0]) for r in cur.fetchall()]

    def describe_sources(self, sources: list[str], access_levels: list[str], latest_only: bool) -> list[dict[str, str]]:
        """Document details for the files a query result names, in the same order; files the caller may not
        see (or that don't exist) are left out."""
        with self._connect(read_only=True) as conn, conn.cursor() as cur:
            self._enter_reader(cur, access_levels, latest_only, timeout_ms=5000)
            cur.execute(sql.SQL("SELECT source, doc_no, version, title, summary FROM {} WHERE source = ANY(%s)").format(
                sql.Identifier(DOCUMENTS_TABLE)), (sources,))
            found = {r[0]: {"source": r[0], "doc_no": r[1], "version": r[2], "title": r[3], "summary": r[4] or ""}
                     for r in cur.fetchall()}
        return [found[s] for s in sources if s in found]

    def list_documents(self, access_levels: list[str], department: str | None = None, doc_type: str | None = None,
                       latest: bool | None = None) -> list[dict[str, Any]]:
        """The document register (M8), read as the reader role: a user never learns that a document above their
        access level exists. Every revision is listed; `latest` True/False filters on is_latest."""
        where, params = [], []
        for column, value in (("department", department), ("doc_type", doc_type)):
            if value:
                where.append(sql.SQL("{} = %s").format(sql.Identifier(column)))
                params.append(value)
        if latest is not None:
            where.append(sql.SQL("is_latest = %s"))
            params.append(latest)
        query = sql.SQL("SELECT source, doc_no, title, department, doc_type, version, date, is_latest, access_level "
                        "FROM {} {} ORDER BY doc_no, date DESC, source").format(
            sql.Identifier(DOCUMENTS_TABLE),
            sql.SQL("WHERE ") + sql.SQL(" AND ").join(where) if where else sql.SQL(""))
        with self._connect(read_only=True) as conn, conn.cursor() as cur:
            self._enter_reader(cur, access_levels, latest_only=False, timeout_ms=5000)
            cur.execute(query, params)
            names = [d.name for d in cur.description]
            return [dict(zip(names, row)) for row in cur.fetchall()]

    def document_summaries(self, access_levels: list[str], limit: int) -> list[dict[str, Any]]:
        """M12.1: the latest revision of each document the caller may see, newest first, with its summary: what the
        Ask page's starter questions are written from. Read as the reader role."""
        query = sql.SQL("SELECT doc_no, title, doc_type, department, summary FROM {} WHERE is_latest "
                        "ORDER BY date DESC NULLS LAST, doc_no LIMIT %s").format(sql.Identifier(DOCUMENTS_TABLE))
        with self._connect(read_only=True) as conn, conn.cursor() as cur:
            self._enter_reader(cur, access_levels, latest_only=False, timeout_ms=5000)
            cur.execute(query, [limit])
            names = [d.name for d in cur.description]
            return [dict(zip(names, row)) for row in cur.fetchall()]

    def document_visible(self, source: str, access_levels: list[str]) -> bool:
        """True if this file is stored and the caller may see it (any revision). Read as the reader role."""
        with self._connect(read_only=True) as conn, conn.cursor() as cur:
            self._enter_reader(cur, access_levels, latest_only=False, timeout_ms=5000)
            cur.execute(sql.SQL("SELECT 1 FROM {} WHERE source = %s").format(sql.Identifier(DOCUMENTS_TABLE)), (source,))
            return cur.fetchone() is not None

    def fact_totals(self, access_levels: list[str]) -> dict[str, dict[str, int]]:
        """{table: {rows, documents}} over the latest revisions the caller may see ("55 defect rows from 11 reports")."""
        totals = {}
        with self._connect(read_only=True) as conn, conn.cursor() as cur:
            self._enter_reader(cur, access_levels, latest_only=True, timeout_ms=5000)
            for name in self._tables:
                cur.execute(sql.SQL("SELECT count(*), count(DISTINCT source) FROM {}").format(sql.Identifier(name)))
                rows, documents = cur.fetchone()
                totals[name] = {"rows": rows, "documents": documents}
        return totals

    def fact_rows(self, table: str, access_levels: list[str]) -> list[dict[str, Any]]:
        """Every row of one fact table the caller may see, latest revisions only (the graph, M8). Reader role."""
        if table not in self._tables and table != LINKS_TABLE:
            raise ValueError(f"unknown fact table '{table}'")
        with self._connect(read_only=True) as conn, conn.cursor() as cur:
            self._enter_reader(cur, access_levels, latest_only=True, timeout_ms=5000)
            try:
                cur.execute(sql.SQL("SELECT * FROM {} ORDER BY source").format(sql.Identifier(table)))
            except psycopg.errors.UndefinedTable:
                if table != LINKS_TABLE:
                    raise
                return []  # M12.1: no document read since the graph step was added
            names = [d.name for d in cur.description]
            return [dict(zip(names, row)) for row in cur.fetchall()]

    def tables(self) -> dict[str, StructuredConfig]:
        """The tables the SQL router may use (`routable` in config). `all_tables()` for every fact table."""
        return {name: cfg for name, cfg in self._tables.items() if cfg.routable}

    def all_tables(self) -> dict[str, StructuredConfig]:
        return dict(self._tables)

    def _enter_reader(self, cur: psycopg.Cursor, access_levels: list[str], latest_only: bool, timeout_ms: int) -> None:
        cur.execute(sql.SQL("SET LOCAL ROLE {}").format(self._id(self._reader)))
        cur.execute("SELECT set_config(%s, %s, true), set_config(%s, %s, true), "
                    "set_config('statement_timeout', %s, true), set_config('search_path', %s, true)",
                    (_LEVELS_SETTING, ",".join(access_levels), _LATEST_SETTING, "on" if latest_only else "off",
                     str(timeout_ms), self._schema))

    # ---------- helpers ----------

    def _connect(self, read_only: bool = False) -> psycopg.Connection:
        conn = psycopg.connect(self._conninfo)
        conn.read_only = read_only  # read-only: Postgres refuses any write in the transaction
        return conn

    def _table(self, name: str) -> sql.Composed:
        return sql.SQL("{}.{}").format(self._id(self._schema), sql.Identifier(name))

    @staticmethod
    def _id(name: str) -> sql.Identifier:
        return sql.Identifier(name)


def _metadata(doc: Document) -> dict[str, Any]:
    return {c: getattr(doc, c) for c in METADATA_COLUMNS}


def build_postgres_store(settings: Settings, config: ClientConfig) -> PostgresStore:
    return PostgresStore(postgres_conninfo(settings), settings.postgres_schema, settings.postgres_reader_role, config)


def postgres_conninfo(settings: Settings) -> str:
    """Connection string from Settings (only used to connect; never printed or logged)."""
    return make_conninfo(
        host=settings.postgres_host, port=settings.postgres_port, dbname=settings.postgres_db,
        user=settings.postgres_app_user, password=settings.postgres_app_password.get_secret_value())
