"""One call to each NVIDIA model; prints timing and whether it came from the cache.

    .venv\\Scripts\\python scripts\\smoke_nvidia.py           # run twice: 2nd run = all cache hits
    .venv\\Scripts\\python scripts\\smoke_nvidia.py --models  # also list the catalog's nemotron model IDs
"""

import sys
import time
from collections.abc import Callable

import httpx

from org_intel.clients.base import Message
from org_intel.clients.nvidia import NvidiaClients, build_nvidia_clients
from org_intel.config.settings import NvidiaSettings, get_nvidia_settings


def timed(name: str, clients: NvidiaClients, fn: Callable[[], str]) -> bool:
    hits_before = clients.cache.hits
    start = time.perf_counter()
    try:
        summary = fn()
    except Exception as exc:  # noqa: BLE001 - report and keep going
        print(f"FAIL  {name:<10} {type(exc).__name__}: {str(exc)[:300]}")
        return False
    ms = (time.perf_counter() - start) * 1000
    source = "cache" if clients.cache.hits > hits_before else "API"
    print(f"OK    {name:<10} {ms:8.0f} ms  [{source}]  {summary}")
    return True


def list_models(settings: NvidiaSettings) -> None:
    headers = {"Authorization": f"Bearer {settings.nvidia_api_key.get_secret_value()}"}
    r = httpx.get(f"{settings.nvidia_base_url.rstrip('/')}/models", headers=headers, timeout=30)
    r.raise_for_status()
    ids = sorted(m["id"] for m in r.json()["data"] if "nemotron" in m["id"])
    print("\nCatalog models containing 'nemotron':")
    for model_id in ids:
        print("  ", model_id)


def main() -> int:
    settings = get_nvidia_settings()
    clients = build_nvidia_clients(settings)
    print(f"Cache folder: {settings.cache_dir}\n")

    results = [
        timed("llm", clients, lambda: repr(clients.llm.chat(
            [Message("user", "Reply with exactly one word: ready")], max_tokens=512)[:60])),
        timed("llm_light", clients, lambda: repr(clients.llm_light.chat(
            [Message("user", "Reply with exactly one word: ready")], max_tokens=512)[:60])),
        timed("embed_doc", clients, lambda: f"dim={len(clients.embedder.embed_documents(
            ['Torque spec for part HX-4421 is 45 Nm.'])[0])}"),
        timed("embed_qry", clients, lambda: f"dim={len(clients.embedder.embed_query(
            'What is the torque for HX-4421?'))}"),
        timed("rerank", clients, lambda: str(clients.reranker.rerank(
            "What is the torque for HX-4421?",
            ["The canteen opens at 8am.", "Torque spec for part HX-4421 is 45 Nm."]))),
    ]

    print(f"\n{sum(results)}/{len(results)} OK   cache hits={clients.cache.hits} misses={clients.cache.misses}")
    if "--models" in sys.argv or not all(results):
        list_models(settings)
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
