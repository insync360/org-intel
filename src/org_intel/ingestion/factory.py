"""Wire the real ingestion parts from settings: Milvus, Postgres, NVIDIA embedder and LLM (M8: shared by
scripts/ingest.py and the API's upload jobs, so both ingest exactly the same way)."""

from dataclasses import dataclass

from org_intel.clients.nvidia import NvidiaClients, build_nvidia_clients
from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.config.settings import Settings, get_nvidia_settings, get_settings
from org_intel.ingestion.pipeline import Enrichment
from org_intel.ingestion.structured import StructuredExtractor, Summarizer
from org_intel.stores.milvus_store import MilvusChunkStore
from org_intel.stores.postgres_store import PostgresStore, build_postgres_store
from org_intel.ingestion.graph_links import GraphLinkExtractor


@dataclass
class IngestApp:
    config: ClientConfig
    clients: NvidiaClients
    store: MilvusChunkStore
    facts: PostgresStore
    enrichment: Enrichment

    def close(self) -> None:
        self.store.close()


def build_ingest_app(settings: Settings | None = None) -> IngestApp:
    settings = settings or get_settings()
    config = load_client_config(settings.client_config_path)
    clients = build_nvidia_clients(get_nvidia_settings())
    store = MilvusChunkStore(settings.milvus_uri, settings.milvus_collection)
    facts = build_postgres_store(settings, config)
    llm = getattr(clients, config.enrichment.model)
    summarizer = Summarizer(llm, config.enrichment) if config.enrichment.summaries else None
    g = config.graph.extraction
    graph = GraphLinkExtractor(getattr(clients, g.model), g) if g.enabled else None
    enrichment = Enrichment(facts, StructuredExtractor(llm, config.enrichment), summarizer, graph)
    return IngestApp(config, clients, store, facts, enrichment)
