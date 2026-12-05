"""Loads `config/client.yaml`: the settings that change per client (doc types, retrieval knobs).

Unknown keys are rejected, so a typo in the YAML fails at startup with a clear message.
"""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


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
    department: str | None = None  # overrides department_default for this doc type


class IngestionConfig(_Strict):
    header_fields: dict[str, str]  # metadata field -> regex; group 1 is the value
    drop_lines: list[str] = Field(default_factory=list)  # regexes for header/footer lines
    heading_pattern: str  # regex for a line that starts a new section
    default_max_tokens: int = Field(gt=0)
    overlap_tokens: int = Field(ge=0)
    max_row_words: int = Field(gt=0)


class RetrievalConfig(_Strict):
    top_k: int = Field(gt=0)
    top_n: int = Field(gt=0)
    decline_threshold: float
    latest_only: bool = True
    rrf_k: int = Field(gt=0)
    id_patterns: list[str] = Field(default_factory=list)
    access_levels: list[str]  # low -> high
    default_access_level: str

    @model_validator(mode="after")
    def _default_level_is_known(self) -> "RetrievalConfig":
        if self.default_access_level not in self.access_levels:
            raise ValueError(f"default_access_level '{self.default_access_level}' is not in access_levels")
        return self


class AnswerConfig(_Strict):
    temperature: float = Field(ge=0)
    max_tokens: int = Field(gt=0)
    max_chunk_chars: int = Field(gt=0)


class EvaluationConfig(_Strict):
    golden_path: Path
    results_dir: Path
    k: int = Field(gt=0)
    access_level: str
    judge_model: Literal["llm", "llm_light"]
    judge_max_tokens: int = Field(gt=0)


class ClientConfig(_Strict):
    client: str
    department_default: str
    doc_types: dict[str, DocTypeConfig]
    metadata: list[str]
    ingestion: IngestionConfig
    retrieval: RetrievalConfig
    answer: AnswerConfig
    evaluation: EvaluationConfig

    @model_validator(mode="after")
    def _eval_level_is_known(self) -> "ClientConfig":
        if self.evaluation.access_level not in self.retrieval.access_levels:
            raise ValueError(f"evaluation.access_level '{self.evaluation.access_level}' is not in access_levels")
        return self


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
