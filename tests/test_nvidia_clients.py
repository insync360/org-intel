"""NVIDIA clients against a fake server (httpx.MockTransport): no key, no internet."""

import json
from pathlib import Path

import httpx
import pytest

from org_intel.clients.base import Message
from org_intel.clients.cache import DiskCache, cache_key
from org_intel.clients.http import CachedPoster, ModelApiError
from org_intel.clients.nvidia import build_nvidia_clients
from org_intel.config.settings import NvidiaSettings

SECRET = "nvapi-test-secret-do-not-store"


class FakeServer:
    """Records requests; answers from a queue of (status, body) or a default handler."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.queue: list[httpx.Response] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.queue:
            return self.queue.pop(0)
        body = json.loads(request.content)
        path = request.url.path
        if path.endswith("/chat/completions"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "ready"}}]})
        if path.endswith("/embeddings"):
            rows = [{"index": i, "embedding": [0.1, 0.2]} for i in range(len(body["input"]))]
            return httpx.Response(200, json={"data": list(reversed(rows))})
        if path.endswith("/reranking"):
            return httpx.Response(200, json={"rankings": [{"index": 0, "logit": -3.0}, {"index": 1, "logit": 5.0}]})
        return httpx.Response(404)

    def body(self, i: int = -1) -> dict:
        return json.loads(self.requests[i].content)


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


@pytest.fixture
def settings(tmp_path: Path) -> NvidiaSettings:
    return NvidiaSettings(
        _env_file=None,
        nvidia_api_key=SECRET,
        nvidia_base_url="https://fake.nvidia/v1",
        llm_model="m-llm",
        llm_light_model="m-light",
        embed_model="m-embed",
        rerank_model="m-rerank",
        rerank_url="https://fake.nvidia/v1/retrieval/m-rerank/reranking",
        cache_dir=tmp_path / "cache",
        embed_batch_size=2,
        nvidia_backoff_seconds=0.01,
    )


def _clients(settings: NvidiaSettings, server: FakeServer):
    http = httpx.Client(transport=httpx.MockTransport(server), headers={"Authorization": f"Bearer {SECRET}"})
    return build_nvidia_clients(settings, http=http)


def test_second_identical_call_is_served_from_cache(settings, server) -> None:
    clients = _clients(settings, server)
    msgs = [Message("user", "hi")]

    assert clients.llm.chat(msgs) == "ready"
    assert clients.llm.chat(msgs) == "ready"

    assert len(server.requests) == 1
    assert clients.cache.hits == 1


def test_cache_survives_restart(settings, server) -> None:
    _clients(settings, server).llm.chat([Message("user", "hi")])
    _clients(settings, server).llm.chat([Message("user", "hi")])  # new objects, same folder

    assert len(server.requests) == 1


def test_api_key_never_written_to_cache(settings, server) -> None:
    clients = _clients(settings, server)
    clients.llm.chat([Message("user", "hi")])
    clients.embedder.embed_query("q")

    files = list(settings.cache_dir.rglob("*.json"))
    assert files
    assert all(SECRET not in f.read_text(encoding="utf-8") for f in files)


def test_429_is_retried_then_succeeds(settings, server) -> None:
    server.queue = [httpx.Response(429), httpx.Response(429, headers={"Retry-After": "0"})]
    waits: list[float] = []
    clients = _clients(settings, server)
    clients.llm._poster._sleep = waits.append  # don't really sleep

    assert clients.llm.chat([Message("user", "hi")]) == "ready"
    assert len(server.requests) == 3
    assert waits == [0.01, 0.0]  # backoff, then server's Retry-After


def test_gives_up_after_max_retries_and_caches_nothing(tmp_path, server) -> None:
    server.queue = [httpx.Response(429)] * 10
    poster = CachedPoster(
        httpx.Client(transport=httpx.MockTransport(server)), DiskCache(tmp_path), 2, 0.0,
        sleep=lambda s: None,
    )
    with pytest.raises(ModelApiError, match="429"):
        poster.post("https://fake/x", {"a": 1})
    assert len(server.requests) == 3  # first try + 2 retries
    assert not list(tmp_path.rglob("*.json"))


def test_client_errors_are_not_retried(settings, server) -> None:
    server.queue = [httpx.Response(401, text="bad key")]
    with pytest.raises(ModelApiError, match="401"):
        _clients(settings, server).llm.chat([Message("user", "hi")])
    assert len(server.requests) == 1


def test_query_and_document_modes(settings, server) -> None:
    clients = _clients(settings, server)

    clients.embedder.embed_query("q")
    assert server.body()["input_type"] == "query"

    vectors = clients.embedder.embed_documents(["a", "b", "c"])  # batch size 2 -> 2 calls
    assert server.body(-2)["input_type"] == "passage"
    assert [len(server.body(i)["input"]) for i in (-2, -1)] == [2, 1]
    assert len(vectors) == 3


def test_rerank_sorted_best_first(settings, server) -> None:
    results = _clients(settings, server).reranker.rerank("q", ["bad", "good"])

    assert [r.index for r in results] == [1, 0]
    assert server.requests[-1].url.path.endswith("/reranking")
    assert server.body()["passages"] == [{"text": "bad"}, {"text": "good"}]


def test_cache_key_ignores_dict_order() -> None:
    assert cache_key("u", {"a": 1, "b": 2}) == cache_key("u", {"b": 2, "a": 1})
    assert cache_key("u", {"a": 1}) != cache_key("u2", {"a": 1})


def test_blank_api_key_gives_clear_error(settings: NvidiaSettings) -> None:
    with pytest.raises(ValueError, match="NVIDIA_API_KEY is empty"):
        NvidiaSettings(**{**settings.model_dump(), "nvidia_api_key": "  "}, _env_file=None)


def test_a_timed_out_call_is_retried_then_succeeds(tmp_path) -> None:
    """M12.2: a long prompt can time out once; that must not stop an ingest or an eval run."""
    calls = []

    def flaky(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json={"ok": True})

    poster = CachedPoster(httpx.Client(transport=httpx.MockTransport(flaky)), DiskCache(tmp_path), 2, 0.0,
                          sleep=lambda s: None)
    assert poster.post("https://x/y", {"a": 1}) == {"ok": True}
    assert len(calls) == 2 and poster.retries == 1
