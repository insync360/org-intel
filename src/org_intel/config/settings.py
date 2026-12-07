"""Settings read from `.env` (and real environment variables).

Every URL, password, path and timeout lives here, never hardcoded elsewhere.
Passwords are `SecretStr`, so printing or logging the settings shows '**********'.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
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
    milvus_collection: str = "org_chunks"  # where ingestion stores chunks

    # Postgres (tables, extracted fields). M8: the app logs in as a non-superuser role, never the admin account.
    # The admin account (POSTGRES_USER/POSTGRES_PASSWORD) is only for Docker and ./dev.ps1 db-setup.
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "orgintel"
    postgres_app_user: str = "kb_app"
    postgres_app_password: SecretStr  # required: no default. Created in Postgres by ./dev.ps1 db-setup
    postgres_schema: str = "kb"  # where ingestion stores structured facts (M6)
    postgres_reader_role: str = "kb_reader"  # no-login role that generated SQL runs as (row-level security)

    # Neo4j (entity graph)
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: SecretStr  # required: no default

    # Key that callers of POST /ask must send in the X-API-Key header. Unset = /ask refuses every call.
    api_key: SecretStr | None = None

    # How long a health check waits before calling a database "down"
    health_timeout_seconds: float = 3.0

    # Swagger pages (/docs, /openapi.json). Off by default: every endpoint but /health needs the API key.
    api_docs: bool = False

    # M8: where document files live. GET /documents/{source}/file looks in upload_dir first, then documents_dir;
    # POST /documents saves uploads to upload_dir. Not secrets.
    documents_dir: Path = Path("data/samples")
    upload_dir: Path = Path("data/uploads")
    # M12: where removed documents and reset uploads are moved to (never deleted, so a reset can be undone)
    removed_dir: Path = Path("data/removed")

    # M12: the first users, made when the users table is empty (bcrypt hashes: ./dev.ps1 deploy hash).
    # The same names Caddy used in M10, so existing passwords keep working. After that, users live in Postgres.
    login_owner_user: str | None = None
    login_owner_hash: SecretStr | None = None
    login_tester_user: str | None = None
    login_tester_hash: SecretStr | None = None
    # M12: send the login cookie over HTTPS only. true on the server; false for http://127.0.0.1 on the laptop
    session_cookie_secure: bool = False


@lru_cache
def get_settings() -> Settings:
    """Load settings once and reuse them."""
    return Settings()


class PostgresAdminSettings(BaseSettings):
    """The Postgres admin (superuser) account. Used ONLY by scripts/setup_db.py to create the app's roles."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "orgintel"
    postgres_user: str = "orgintel"
    postgres_password: SecretStr  # required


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

    @field_validator("nvidia_api_key")
    @classmethod
    def _key_not_blank(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("NVIDIA_API_KEY is empty in .env: paste your build.nvidia.com key there")
        return value


@lru_cache
def get_nvidia_settings() -> NvidiaSettings:
    return NvidiaSettings()


class UiSettings(BaseSettings):
    """Settings for the demo web page (M7). Kept separate: the page needs no database passwords."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    api_url: str = "http://localhost:8000"  # where the page sends questions (POST /ask)
    api_key: SecretStr | None = None  # sent as X-API-Key; never shown on the page
    client_config_path: Path = Path("config/client.yaml")


def get_ui_settings() -> UiSettings:
    return UiSettings()
