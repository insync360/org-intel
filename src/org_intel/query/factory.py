"""Wire the real query pipeline from settings: Milvus + NVIDIA embedder, reranker and LLM."""

from dataclasses import dataclass

from org_intel.clients.nvidia import NvidiaClients, build_nvidia_clients
from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.config.settings import Settings, get_nvidia_settings, get_settings
from org_intel.query.answerer import Answerer
from org_intel.query.pipeline import QueryPipeline
from org_intel.query.retriever import HybridRetriever
from org_intel.stores.milvus_store import MilvusChunkStore


@dataclass
class QueryApp:
    pipeline: QueryPipeline
    store: MilvusChunkStore
    clients: NvidiaClients
    config: ClientConfig


def build_query_app(settings: Settings | None = None) -> QueryApp:
    settings = settings or get_settings()
    config = load_client_config(settings.client_config_path)
    clients = build_nvidia_clients(get_nvidia_settings())
    store = MilvusChunkStore(settings.milvus_uri, settings.milvus_collection)
    retriever = HybridRetriever(store, clients.embedder, config.retrieval)
    answerer = Answerer(clients.llm, config.answer)
    return QueryApp(QueryPipeline(retriever, clients.reranker, answerer, config), store, clients, config)
