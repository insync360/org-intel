"""Wire the real query pipeline from settings: Milvus + Postgres + NVIDIA embedder, reranker and LLMs."""

from dataclasses import dataclass

from org_intel.clients.nvidia import NvidiaClients, build_nvidia_clients
from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.config.settings import Settings, get_nvidia_settings, get_settings
from org_intel.query.answerer import Answerer
from org_intel.query.pipeline import QueryPipeline
from org_intel.query.retriever import HybridRetriever
from org_intel.query.rewriter import LlmRewriter
from org_intel.query.router import Router
from org_intel.query.sql_route import SqlRoute
from org_intel.stores.milvus_store import MilvusChunkStore
from org_intel.stores.postgres_store import PostgresStore, build_postgres_store


@dataclass
class QueryApp:
    pipeline: QueryPipeline
    store: MilvusChunkStore
    clients: NvidiaClients
    config: ClientConfig
    facts: PostgresStore | None = None  # None when routing is off


def build_query_app(settings: Settings | None = None, routing: bool | None = None, read_cache: bool = True) -> QueryApp:
    """`routing` overrides config `routing.enabled` (the evaluation compares off vs on on the same data).
    `read_cache` False: every model call goes to the API (the latency run, M8); responses are still saved."""
    settings = settings or get_settings()
    config = load_client_config(settings.client_config_path)
    if routing is not None:
        config.routing.enabled = routing
    clients = build_nvidia_clients(get_nvidia_settings(), read_cache=read_cache)
    store = MilvusChunkStore(settings.milvus_uri, settings.milvus_collection)
    retriever = HybridRetriever(store, clients.embedder, config.retrieval)
    answerer = Answerer(clients.llm, config.answer)
    router = sql_route = facts = None
    if config.routing.enabled:
        llm = getattr(clients, config.routing.model)
        facts = build_postgres_store(settings, config)
        router = Router(llm, facts.tables(), config.routing.router_max_tokens)
        sql_route = SqlRoute(llm, facts, config)
    memory = config.memory
    rewriter = LlmRewriter(getattr(clients, memory.model), memory.history_turns, memory.max_tokens,
                           memory.max_answer_chars, memory.request_options)
    pipeline = QueryPipeline(retriever, clients.reranker, answerer, config, router, sql_route, rewriter)
    return QueryApp(pipeline, store, clients, config, facts)
