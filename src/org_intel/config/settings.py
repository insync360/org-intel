"""Settings read from `.env` (and real environment variables).

Every URL, password, path and timeout lives here, never hardcoded elsewhere.
Passwords are `SecretStr`, so printing or logging the settings shows '**********'.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # .env also holds names used by later milestones (e.g. NVIDIA)
    )

    # Per-client config file
    client_config_path: Path = Path("config/client.yaml")

    # Milvus (vector + BM25 search)
    milvus_uri: str = "http://localhost:19530"

    # Postgres (tables, extracted fields)
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "orgintel"
    postgres_user: str = "orgintel"
    postgres_password: SecretStr  # required: no default

    # Neo4j (entity graph)
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: SecretStr  # required: no default

    # How long a health check waits before calling a database "down"
    health_timeout_seconds: float = 3.0


@lru_cache
def get_settings() -> Settings:
    """Load settings once and reuse them."""
    return Settings()


class NvidiaSettings(BaseSettings):
    """Model API settings. Kept separate so model scripts run without database passwords."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    nvidia_api_key: SecretStr  # required
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"

    llm_model: str
    llm_light_model: str
    embed_model: str
    rerank_model: str
    rerank_url: str  # full reranking URL (not under nvidia_base_url)

    embed_truncate: str = "END"  # NONE | START | END: what to do with over-long text
    embed_batch_size: int = 50

    cache_dir: Path = Path("data/cache")
    nvidia_timeout_seconds: float = 60.0
    nvidia_max_retries: int = 5
    nvidia_backoff_seconds: float = 2.0  # first wait; doubles each retry


@lru_cache
def get_nvidia_settings() -> NvidiaSettings:
    return NvidiaSettings()
