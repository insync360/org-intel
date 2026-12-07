"""NVIDIA API catalog (build.nvidia.com) clients for chat, embeddings and reranking."""

from dataclasses import dataclass

import httpx

from org_intel.clients.base import Message, RerankResult
from org_intel.clients.cache import DiskCache
from org_intel.clients.http import CachedPoster, ModelApiError
from org_intel.config.settings import NvidiaSettings


class NvidiaChat:
    def __init__(self, poster: CachedPoster, base_url: str, model: str) -> None:
        self._poster = poster
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self.model = model

    def chat(self, messages: list[Message], **options: object) -> str:
        payload = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            **options,  # e.g. temperature, max_tokens
        }
        data = self._poster.post(self._url, payload)
        try:
            return data["choices"][0]["message"].get("content") or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelApiError(f"Unexpected chat response shape: {str(data)[:300]}") from exc


class NvidiaEmbedder:
    """Same model, two modes: 'passage' for documents, 'query' for questions."""

    def __init__(
        self, poster: CachedPoster, base_url: str, model: str, truncate: str, batch_size: int
    ) -> None:
        self._poster = poster
        self._url = f"{base_url.rstrip('/')}/embeddings"
        self.model = model
        self._truncate = truncate
        self._batch_size = batch_size

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            vectors += self._embed(texts[start : start + self._batch_size], "passage")
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], "query")[0]

    def _embed(self, texts: list[str], input_type: str) -> list[list[float]]:
        payload = {
            "model": self.model,
            "input": texts,
            "input_type": input_type,
            "encoding_format": "float",
            "truncate": self._truncate,
        }
        data = self._poster.post(self._url, payload)
        rows = sorted(data["data"], key=lambda row: row["index"])
        return [row["embedding"] for row in rows]


class NvidiaReranker:
    def __init__(self, poster: CachedPoster, url: str, model: str) -> None:
        self._poster = poster
        self._url = url
        self.model = model

    def rerank(self, query: str, passages: list[str]) -> list[RerankResult]:
        if not passages:
            return []
        payload = {
            "model": self.model,
            "query": {"text": query},
            "passages": [{"text": p} for p in passages],
        }
        data = self._poster.post(self._url, payload)
        results = [RerankResult(index=r["index"], score=r["logit"]) for r in data["rankings"]]
        return sorted(results, key=lambda r: r.score, reverse=True)


@dataclass
class NvidiaClients:
    llm: NvidiaChat
    llm_light: NvidiaChat
    embedder: NvidiaEmbedder
    reranker: NvidiaReranker
    cache: DiskCache
    poster: CachedPoster  # M8: read_cache switch and the retry count


def build_nvidia_clients(settings: NvidiaSettings, http: httpx.Client | None = None,
                         read_cache: bool = True) -> NvidiaClients:
    """Wire everything from settings. Pass `http` in tests to fake the network.
    `read_cache` False: every request goes to the API (latency runs); responses are still saved."""
    if http is None:
        http = httpx.Client(
            headers={"Authorization": f"Bearer {settings.nvidia_api_key.get_secret_value()}"},
            timeout=settings.nvidia_timeout_seconds,
        )
    cache = DiskCache(settings.cache_dir)
    poster = CachedPoster(http, cache, settings.nvidia_max_retries, settings.nvidia_backoff_seconds,
                          read_cache=read_cache)
    base = settings.nvidia_base_url
    return NvidiaClients(
        llm=NvidiaChat(poster, base, settings.llm_model),
        llm_light=NvidiaChat(poster, base, settings.llm_light_model),
        embedder=NvidiaEmbedder(
            poster, base, settings.embed_model, settings.embed_truncate, settings.embed_batch_size
        ),
        reranker=NvidiaReranker(poster, settings.rerank_url, settings.rerank_model),
        cache=cache,
        poster=poster,
    )
