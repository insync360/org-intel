"""Disk cache for model API responses.

Key = SHA-256 of the URL + request body (never the API key).
Each response is one JSON file: data/cache/<first 2 chars>/<hash>.json
"""

import hashlib
import json
from pathlib import Path
from typing import Any


def cache_key(url: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps({"url": url, "payload": payload}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class DiskCache:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.hits = 0
        self.misses = 0

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> Any | None:
        path = self._path(key)
        if not path.is_file():
            self.misses += 1
            return None
        self.hits += 1
        return json.loads(path.read_text(encoding="utf-8"))["response"]

    def put(self, key: str, url: str, payload: dict[str, Any], response: Any) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {"url": url, "request": payload, "response": response}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)  # atomic: no half-written cache files
