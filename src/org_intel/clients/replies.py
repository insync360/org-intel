"""Small helpers for reading LLM replies: drop hidden reasoning, find the JSON in the text."""

import json
import re
from typing import Any

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE = re.compile(r"```(?:json|sql)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def strip_think(raw: str) -> str:
    """Remove <think>...</think> blocks some models put before the answer."""
    return _THINK.sub("", raw or "").strip()


def find_json_object(raw: str) -> dict[str, Any] | None:
    """The first JSON object in a reply (bare, fenced, or with text around it); None if there is none."""
    text = strip_think(raw)
    candidates = [m.group(1) for m in _FENCE.finditer(text)] + [text]
    for candidate in candidates:
        start, end = candidate.find("{"), candidate.rfind("}")
        if start == -1 or end <= start:
            continue
        try:
            data = json.loads(candidate[start:end + 1])
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return None
