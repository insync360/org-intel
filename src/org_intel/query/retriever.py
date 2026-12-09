"""Retrieval: find candidate chunks for a question, respecting latest-only and access filters.

The pipeline depends only on the `Retriever` Protocol. Later routes (SQL for numbers, the graph for
multi-hop, summaries for themes) are new classes behind the same Protocol.
"""

import json
from dataclasses import dataclass, replace
from typing import Any, Protocol

from org_intel.clients.base import Embedder
from org_intel.config.client_config import RetrievalConfig

HYBRID, EXACT_ID, SUMMARY = "hybrid", "exact_id", "summary"


@dataclass
class Candidate:
    id: str
    text: str
    source: str
    doc_no: str
    title: str
    version: str
    page: int
    doc_type: str
    access_level: str
    found_by: str  # HYBRID, EXACT_ID or SUMMARY
    rerank_score: float | None = None
    chunk_index: int = 0  # position in its document (M12.1: to fetch the passages around it)

    @classmethod
    def from_row(cls, row: dict[str, Any], found_by: str) -> "Candidate":
        names = ("id", "text", "source", "doc_no", "title", "version", "page", "doc_type", "access_level")
        return cls(**{n: row[n] for n in names}, found_by=found_by, chunk_index=int(row.get("chunk_index") or 0))


class Retriever(Protocol):
    def unknown_ids(self, codes: list[str]) -> list[str]: ...

    def retrieve(self, question: str, codes: list[str], access_level: str) -> list[Candidate]: ...

    def retrieve_summaries(self, question: str, access_level: str, limit: int) -> list[Candidate]: ...


class UnknownAccessLevelError(ValueError):
    """The requested access level is not one of the configured `access_levels`."""


def allowed_levels(access_level: str, levels: list[str]) -> list[str]:
    """A user sees their own level and every lower one (levels are listed low -> high)."""
    if access_level not in levels:
        raise UnknownAccessLevelError(f"Unknown access level '{access_level}' (known: {', '.join(levels)})")
    return levels[: levels.index(access_level) + 1]


# Which chunks a search looks at: the normal text chunks, or the one summary chunk per document (M6)
TEXT_CHUNKS, SUMMARY_CHUNKS = "chunk_index >= 0", "chunk_index == -1"


def build_filter(access_level: str, config: RetrievalConfig, chunks: str = TEXT_CHUNKS) -> str:
    """Milvus filter: latest revisions only (if configured), the access levels the user may see, chunk kind."""
    parts = [f"access_level in {json.dumps(allowed_levels(access_level, config.access_levels))}", chunks]
    if config.latest_only:
        parts.insert(0, "is_latest == true")
    return " and ".join(parts)


class HybridChunkStore(Protocol):
    """The store methods retrieval needs (MilvusChunkStore implements them)."""

    def hybrid_search(
        self, vector: list[float], text: str, limit: int, filter_expr: str, rrf_k: int
    ) -> list[dict[str, Any]]: ...

    def chunks_containing(self, code: str, limit: int, filter_expr: str = "") -> list[dict[str, Any]]: ...

    def id_exists(self, code: str) -> bool: ...

    def chunks_of(self, source: str, indexes: list[int], access_level: str) -> list[dict[str, Any]]: ...


def join_passages(texts: list[str]) -> str:
    """M12.1: neighbouring passages as one text, in reading order. Every passage starts with the same context line
    (document and title): it is kept once. Neighbours overlap (the chunker repeats the last lines of a passage at
    the start of the next): repeated lines are dropped."""
    if not texts:
        return ""
    head, *body = texts[0].split("\n")
    lines = list(body)
    for text in texts[1:]:
        nxt = text.split("\n")[1:]
        overlap = next((k for k in range(min(len(lines), len(nxt)), 0, -1) if lines[-k:] == nxt[:k]), 0)
        lines += nxt[overlap:]
    return "\n".join([head, *lines])


class HybridRetriever:
    """Dense + BM25 hybrid search, plus every allowed chunk that contains a code from the question."""

    def __init__(self, store: HybridChunkStore, embedder: Embedder, config: RetrievalConfig) -> None:
        self._store = store
        self._embedder = embedder
        self._config = config

    def unknown_ids(self, codes: list[str]) -> list[str]:
        return [code for code in codes if not self._store.id_exists(code)]

    def retrieve(self, question: str, codes: list[str], access_level: str) -> list[Candidate]:
        expr = build_filter(access_level, self._config)
        k = self._config.top_k
        vector = self._embedder.embed_query(question)
        rows = [(r, HYBRID) for r in self._store.hybrid_search(vector, question, k, expr, self._config.rrf_k)]
        for code in codes:
            rows += [(r, EXACT_ID) for r in self._store.chunks_containing(code, k, expr)]
        return _dedupe([Candidate.from_row(row, found_by) for row, found_by in rows])

    def expand(self, candidates: list[Candidate], neighbours: int) -> list[Candidate]:
        """M12.1: each candidate with the `neighbours` passages before and after it from the same document, joined.
        Read at the candidate's own access level, so this can never show more than the passage itself could.
        Summary chunks (index -1) and an unreachable store leave a candidate as it was."""
        out = []
        for c in candidates:
            if neighbours <= 0 or c.chunk_index < 0:
                out.append(c)
                continue
            wanted = [i for i in range(c.chunk_index - neighbours, c.chunk_index + neighbours + 1) if i >= 0]
            rows = {int(r["chunk_index"]): r["text"] for r in self._store.chunks_of(c.source, wanted, c.access_level)}
            rows[c.chunk_index] = c.text
            texts = [rows[i] for i in sorted(rows)]
            out.append(replace(c, text=join_passages(texts)))
        return out

    def retrieve_summaries(self, question: str, access_level: str, limit: int) -> list[Candidate]:
        """Hybrid search over the summary chunks only (theme questions, M6)."""
        expr = build_filter(access_level, self._config, SUMMARY_CHUNKS)
        vector = self._embedder.embed_query(question)
        rows = self._store.hybrid_search(vector, question, limit, expr, self._config.rrf_k)
        return [Candidate.from_row(row, SUMMARY) for row in rows]


def _dedupe(candidates: list[Candidate]) -> list[Candidate]:
    """Keep the first occurrence of each chunk (hybrid hits come first)."""
    seen: dict[str, Candidate] = {}
    for c in candidates:
        seen.setdefault(c.id, c)
    return list(seen.values())
