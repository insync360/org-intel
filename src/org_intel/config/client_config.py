"""Loads `config/client.yaml`: the settings that change per client (doc types, retrieval knobs).

Unknown keys are rejected, so a typo in the YAML fails at startup with a clear message.
"""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DocTypeConfig(_Strict):
    match: str | None = None  # filename pattern, e.g. "SOP-*"; None for the default type
    chunker: str = "default"
    max_tokens: int | None = None
    keyword_boost: bool = False
    tables_to_sql: bool = False
    extract_fields: list[str] = Field(default_factory=list)
    extract_attributes: list[str] = Field(default_factory=list)


class RetrievalConfig(_Strict):
    top_k: int = Field(gt=0)
    top_n: int = Field(gt=0)
    decline_threshold: float
    latest_only: bool = True


class ClientConfig(_Strict):
    client: str
    department_default: str
    doc_types: dict[str, DocTypeConfig]
    metadata: list[str]
    retrieval: RetrievalConfig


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
