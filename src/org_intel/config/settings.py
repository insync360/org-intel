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
