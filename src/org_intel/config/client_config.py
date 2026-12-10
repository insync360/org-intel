"""Loads `config/client.yaml`: the settings that change per client (doc types, retrieval knobs).

Unknown keys are rejected, so a typo in the YAML fails at startup with a clear message.
"""

import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


ModelName = Literal["llm", "llm_light"]
ColumnType = Literal["text", "int", "bool", "month", "date"]
_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,40}$")
# Every structured row carries these, so they can't be used as column names (see stores/postgres_store.py)
METADATA_COLUMNS = ("source", "doc_no", "doc_type", "department", "date", "version", "is_latest", "access_level")


def _check_identifier(name: str, what: str) -> str:
    if not _IDENTIFIER.match(name):
        raise ValueError(f"{what} '{name}' must be lower_snake_case (letters, digits, _)")
    return name


class ColumnConfig(_Strict):
    type: ColumnType
    description: str  # shown to the LLM that extracts the value and to the LLM that writes SQL


class StructuredConfig(_Strict):
    """Facts this doc type puts into a Postgres table at ingestion (M6)."""

    table: str
    rows: Literal["one", "many"]  # one row per document (a contract) or many (a defect table)
    description: str  # what one row means
    columns: dict[str, ColumnConfig]
    routable: bool = True  # M8: False = stored and used (e.g. by the graph) but not offered to the SQL router

    @model_validator(mode="after")
    def _names_are_safe(self) -> "StructuredConfig":
        _check_identifier(self.table, "table")
        for name in self.columns:
            _check_identifier(name, "column")
            if name in METADATA_COLUMNS:
                raise ValueError(f"column '{name}' clashes with a metadata column {METADATA_COLUMNS}")
        return self


class DocTypeConfig(_Strict):
    match: str | None = None  # filename pattern, e.g. "SOP-*"; None for the default type
    chunker: str = "default"
    max_tokens: int | None = None
    keyword_boost: bool = False
    structured: StructuredConfig | None = None  # facts -> Postgres (M6)
    department: str | None = None  # overrides department_default for this doc type
    pdf_text: Literal["plain", "layout", "tables"] | None = None  # M12.2: overrides ingestion.pdf_text for this doc type


class IngestionConfig(_Strict):
    header_fields: dict[str, str]  # metadata field -> regex; group 1 is the value
    drop_lines: list[str] = Field(default_factory=list)  # regexes for header/footer lines
    heading_pattern: str  # regex for a line that starts a new section
    default_max_tokens: int = Field(gt=0)
    overlap_tokens: int = Field(ge=0)
    max_row_words: int = Field(gt=0)
    # M12.1: the access level of a document whose page 1 has no classification line (your own PDFs usually don't).
    # None: use retrieval.default_access_level. A classification word not in retrieval.access_levels gets the highest.
    default_access_level: str | None = None
    # M12.2: how PDF text is read. "plain": pypdf's text order (a table's columns come one after the other).
    # "layout": each line as it looks on the page, table cells side by side (separated by " | ").
    # "tables": layout text only on pages with table rows (table_min_rows rows of 3+ cells), plain text elsewhere,
    # so two-column prose is not interleaved line by line.
    pdf_text: Literal["plain", "layout", "tables"] = "plain"
    table_min_rows: int = Field(default=2, gt=0)
    # M12.2: change this when reading or cutting changes. A document read with another version is read again
    # (by ./dev.ps1 ingest, and on the server at API start for the uploads). "" = the file's bytes alone decide.
    reading_version: str = ""
    # M12.2, chunker "sections": lines that start a section (manual headings such as "4.13.1 Clamping Force ...").
    # A passage prefers to end before one, once it holds section_min_share of its max_tokens.
    section_patterns: list[str] = Field(default_factory=list)
    section_min_share: float = Field(default=0.3, gt=0, le=1)


class RetrievalConfig(_Strict):
    top_k: int = Field(gt=0)
    top_n: int = Field(gt=0)
    decline_threshold: float
    latest_only: bool = True
    rrf_k: int = Field(gt=0)
    id_patterns: list[str] = Field(default_factory=list)
    access_levels: list[str]  # low -> high
    default_access_level: str
    # M12: a declined question still shows up to related_max passages scoring at least this (a lower bar than
    # decline_threshold), as "closest passages". None: show none.
    related_threshold: float | None = None
    related_max: int = Field(default=3, ge=0)
    # M12.1: each passage sent to the LLM also brings this many passages before and after it (same document),
    # so a procedure, list or table cut at a passage boundary reaches the model whole. 0 = off.
    neighbours: int = Field(default=0, ge=0, le=3)

    @model_validator(mode="after")
    def _default_level_is_known(self) -> "RetrievalConfig":
        if self.default_access_level not in self.access_levels:
            raise ValueError(f"default_access_level '{self.default_access_level}' is not in access_levels")
        return self


class AnswerConfig(_Strict):
    temperature: float = Field(ge=0)
    max_tokens: int = Field(gt=0)
    max_chunk_chars: int = Field(gt=0)
    # M12.1: the hidden reasoning can use the whole budget and leave no answer text. Then ask once more with this
    # budget and these options (reasoning off). None = no retry.
    retry_max_tokens: int | None = Field(default=None, gt=0)
    retry_options: dict[str, Any] = {}


class EnrichmentConfig(_Strict):
    """Work done once per document at ingestion (M6): structured facts and a summary."""

    model: ModelName
    extraction_max_tokens: int = Field(gt=0)
    # M8: one retry when the reply can't be read (hidden reasoning used the whole budget): this budget, these
    # request options (e.g. reasoning off). None = no retry.
    extraction_retry_max_tokens: int | None = Field(default=None, gt=0)
    extraction_retry_options: dict[str, Any] = Field(default_factory=dict)
    summaries: bool = True
    summary_max_tokens: int = Field(gt=0)
    max_document_chars: int = Field(gt=0)  # longer documents are cut before they go to the LLM


class RoutingConfig(_Strict):
    """Question time (M6): pick SQL, summaries or normal search."""

    enabled: bool = True
    model: ModelName
    router_max_tokens: int = Field(gt=0)
    sql_max_tokens: int = Field(gt=0)
    sql_repair_attempts: int = Field(ge=0)  # after a database error, show the error to the SQL writer this often
    statement_timeout_ms: int = Field(gt=0)
    max_rows: int = Field(gt=0)
    max_distinct_values: int = Field(gt=0)  # example values per text column shown to the SQL writer
    summary_top_k: int = Field(gt=0)


class MemoryConfig(_Strict):
    """Conversation memory (M8): a follow-up is rewritten into a standalone question before routing."""

    history_turns: int = Field(gt=0)  # last N turns the rewriter sees
    model: ModelName
    max_tokens: int = Field(gt=0)  # includes hidden reasoning tokens
    max_answer_chars: int = Field(gt=0)  # each earlier answer is cut to this length in the prompt
    request_options: dict[str, Any] = {}  # extra fields for the model call, e.g. turn hidden reasoning off


class ConversationConfig(_Strict):
    """M12: greetings and "what can you do" get a short reply without searching (the router's chat route)."""

    enabled: bool = False
    model: ModelName = "llm_light"
    max_tokens: int = Field(default=512, gt=0)
    catalog_max_docs: int = Field(default=40, gt=0)  # document titles the reply may mention
    request_options: dict[str, Any] = {}


class IntroConfig(_Strict):
    """M12.1: the Ask page's starter questions and the subtitle under the brand, written by the model from the
    documents the person may see (cached: one call per document set and access level)."""

    enabled: bool = False
    model: ModelName = "llm_light"
    questions: int = Field(default=5, gt=0, le=10)
    max_tokens: int = Field(default=600, gt=0)
    max_docs: int = Field(default=30, gt=0)  # newest documents the prompt reads (titles and summaries)
    summary_chars: int = Field(default=300, gt=0)  # of each summary
    request_options: dict[str, Any] = {}


class SuggestionsConfig(_Strict):
    """M12: after an answer, up to `max` follow-up questions the cited passages can answer."""

    enabled: bool = False
    max: int = Field(default=3, gt=0)
    model: ModelName = "llm_light"
    max_tokens: int = Field(default=512, gt=0)
    max_source_chars: int = Field(default=6000, gt=0)
    request_options: dict[str, Any] = {}


class UploadsConfig(_Strict):
    """Documents uploaded through the API (M8): checks, and how many finished jobs are remembered."""

    max_mb: float | None = Field(default=None, gt=0)  # None: no limit per file (the disk reserve still applies)
    min_free_mb: int = Field(default=2048, ge=0)       # refuse an upload that would leave less free disk than this
    allowed_extensions: list[str] = [".pdf"]
    jobs_kept: int = Field(gt=0)
    # Time estimate for a new document: base + per_page * pages, learned from finished uploads as they happen
    estimate_base_seconds: float = Field(default=15, ge=0)
    estimate_seconds_per_page: float = Field(default=4, ge=0)
    estimate_learn_from: int = Field(default=20, gt=0)  # the last N finished uploads


class ProofConfig(_Strict):
    """Which runs the Proof screen compares by default (M8): the newest run with each label."""

    baseline: str  # e.g. "router-off"
    current: str  # e.g. "router-on"
    regression_upto: int = Field(gt=0)  # questions Q01..Qn are the frozen regression set


class EvaluationConfig(_Strict):
    golden_path: Path
    results_dir: Path
    k: int = Field(gt=0)
    access_level: str
    judge_model: ModelName
    judge_max_tokens: int = Field(gt=0)
    judge_retry_max_tokens: int | None = Field(default=None, gt=0)  # one retry when the judge's reply is unreadable
    faithfulness_model: ModelName  # M8: the judge that checks every claim against the sources the model was given
    faithfulness_max_tokens: int = Field(gt=0)
    faithfulness_retry_options: dict[str, Any] = Field(default_factory=dict)  # unreadable reply: one retry with these
    proof: ProofConfig


class GraphDefects(_Strict):
    """Machine -> part links ("has defects on"), from a fact table."""

    table: str
    machine: str
    part: str
    kind: str  # defect type column
    count: str  # defect count column


class GraphComponents(_Strict):
    """Part -> component links ("uses"), and the supplier a spec names for the component."""

    table: str
    part: str
    component: str
    code: str
    supplier: str


class GraphContracts(_Strict):
    """Supplier -> contract links ("under contract"); `supplies` is matched against components."""

    table: str
    supplier: str
    supplies: str
    details: list[str] = Field(default_factory=list)  # columns shown on the contract node


class GraphExtractionConfig(_Strict):
    """M12.1: at ingestion the model lists the entities of ANY document and how they link (stored in doc_links),
    so the graph is not limited to the fact tables. It reads `max_chars` of text spread over the document, in
    windows of `window_chars` (one model call each)."""

    enabled: bool = False
    model: ModelName = "llm_light"
    entity_types: list[str] = ["machine", "part", "component", "supplier", "material", "tool", "procedure",
                               "standard", "system"]
    max_chars: int = Field(default=12000, gt=0)
    window_chars: int = Field(default=6000, gt=0)
    max_links: int = Field(default=30, gt=0)  # per window
    max_tokens: int = Field(default=1500, gt=0)
    request_options: dict[str, Any] = {}


class GraphConfig(_Strict):
    """GET /graph (M8): which fact tables and columns hold the entities. Built from Postgres for now."""

    defects: GraphDefects
    components: GraphComponents
    contracts: GraphContracts
    min_match_word: int = Field(default=4, gt=0)  # rule 3: a component-name word this long must be in `supplies`
    extraction: GraphExtractionConfig = GraphExtractionConfig()  # M12.1
    max_nodes: int = Field(default=80, gt=0)  # M12.1: the best-linked entities shown, so a big library stays readable


class ExampleQuestion(_Strict):
    text: str = Field(min_length=3)
    shows: str  # what the example demonstrates, e.g. "sql route" or "declines"


class UiRole(_Strict):
    label: str  # a user's role (M12): it decides the access level, and admins manage people and documents
    access_level: str
    admin: bool = False


class AccountsConfig(_Strict):
    """M12: in-app login. Users live in Postgres (schema `app`); each has one of ui.roles."""

    session_days: float = Field(default=7, gt=0)  # a login lasts this long
    max_failed_logins: int = Field(default=5, gt=0)  # then that username (or address) waits lockout_minutes
    lockout_minutes: float = Field(default=15, gt=0)
    cookie_name: str = "kb_session"
    min_password_chars: int = Field(default=10, ge=8)
    owner_role: str = "Administrator"  # the first users, made from LOGIN_OWNER_* / LOGIN_TESTER_* in .env
    tester_role: str = "Quality engineer"


class ChatsConfig(_Strict):
    """M12: saved conversations."""

    title_chars: int = Field(default=60, gt=10)  # a new chat is named after its first question, cut to this
    list_limit: int = Field(default=200, gt=0)  # chats shown in the sidebar, newest first


class OpenItem(_Strict):
    """A known gap shown on the Proof screen; its score is read from the latest run."""

    item: str
    fix: str
    status: str
    failure_type: str | None = None  # score = correct of answerable for this type ...
    question: str | None = None  # ... or the outcome of one question


class UiConfig(_Strict):
    """The demo web pages: Streamlit (M7) and the showcase app (M9). Both talk to the API only."""

    title: str
    request_timeout_s: float = Field(gt=0)  # one answer can take ~20 s (router + SQL + answer)
    history_size: int = Field(ge=0)  # earlier questions kept on the page
    brand: str = "org-intel"
    site: str = ""
    roles: list[UiRole] = []
    default_role: str | None = None
    failure_type_labels: dict[str, str] = {}
    open_items: list[OpenItem] = []
    example_questions: list[ExampleQuestion] = []

    @model_validator(mode="after")
    def _default_role_exists(self) -> "UiConfig":
        if self.default_role and self.default_role not in {r.label for r in self.roles}:
            raise ValueError(f"ui.default_role '{self.default_role}' is not one of ui.roles")
        return self


class ClientConfig(_Strict):
    client: str
    department_default: str
    doc_types: dict[str, DocTypeConfig]
    metadata: list[str]
    ingestion: IngestionConfig
    retrieval: RetrievalConfig
    answer: AnswerConfig
    enrichment: EnrichmentConfig
    routing: RoutingConfig
    memory: MemoryConfig
    uploads: UploadsConfig
    evaluation: EvaluationConfig
    graph: GraphConfig
    ui: UiConfig
    accounts: AccountsConfig = AccountsConfig()
    chats: ChatsConfig = ChatsConfig()
    conversation: ConversationConfig = ConversationConfig()
    suggestions: SuggestionsConfig = SuggestionsConfig()
    intro: IntroConfig = IntroConfig()

    @model_validator(mode="after")
    def _eval_level_is_known(self) -> "ClientConfig":
        if self.evaluation.access_level not in self.retrieval.access_levels:
            raise ValueError(f"evaluation.access_level '{self.evaluation.access_level}' is not in access_levels")
        default = self.ingestion.default_access_level
        if default is not None and default not in self.retrieval.access_levels:
            raise ValueError(f"ingestion.default_access_level '{default}' is not in access_levels")
        for role in self.ui.roles:
            if role.access_level not in self.retrieval.access_levels:
                raise ValueError(f"ui role '{role.label}': access level '{role.access_level}' is not in access_levels")
        labels = {r.label for r in self.ui.roles}
        for name in ("owner_role", "tester_role"):
            role = getattr(self.accounts, name)
            if self.ui.roles and role not in labels:
                raise ValueError(f"accounts.{name} '{role}' is not one of ui.roles")
        tables = [t.structured.table for t in self.doc_types.values() if t.structured]
        if len(tables) != len(set(tables)):
            raise ValueError(f"two doc types use the same structured table: {tables}")
        self._graph_columns_exist()
        return self

    def _graph_columns_exist(self) -> None:
        columns = {s.table: set(s.columns) for s in self.structured_types().values()}
        for name, part in (("defects", self.graph.defects), ("components", self.graph.components),
                           ("contracts", self.graph.contracts)):
            if part.table not in columns:
                raise ValueError(f"graph.{name}.table '{part.table}' is not a structured table")
            wanted = [v for k, v in part.model_dump().items() if k not in ("table", "details")]
            wanted += getattr(part, "details", [])
            missing = [c for c in wanted if c not in columns[part.table]]
            if missing:
                raise ValueError(f"graph.{name}: columns {missing} are not in table '{part.table}'")

    def role(self, label: str) -> UiRole | None:
        return next((r for r in self.ui.roles if r.label == label), None)

    def structured_types(self) -> dict[str, StructuredConfig]:
        """{doc_type: its structured config}, only for doc types that have one."""
        return {name: t.structured for name, t in self.doc_types.items() if t.structured}


class ClientConfigError(ValueError):
    """The client YAML file is missing or invalid."""


def load_client_config(path: Path) -> ClientConfig:
    """Read and validate a client YAML file."""
    if not path.is_file():
        raise ClientConfigError(f"Client config not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return ClientConfig.model_validate(raw)
    except (yaml.YAMLError, ValueError) as exc:
        raise ClientConfigError(f"Invalid client config {path}:\n{exc}") from exc
