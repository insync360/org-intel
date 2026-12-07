"""The Proof screen's numbers (M8), read from the committed result files in eval/results/.

Metrics are computed from a run's rows, so result files written before a measure existed still load: that measure
is null. Run names are only ever matched against the files that exist (never turned into a path from user input).
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from org_intel.evaluation.compare import RANK, flips
from org_intel.evaluation.metrics import mean

_RUN = re.compile(r"^(?P<date>\d{4}-\d{2}-\d{2})(?:-(?P<label>.+?))?(?:-(?P<n>\d+))?$")


@dataclass(frozen=True)
class RunName:
    run: str  # file stem, e.g. "2026-12-06-router-off-3"
    date: str
    label: str  # e.g. "router-off" ("" for the first runs, which had no label)
    n: int  # 1, 2, 3 ... for runs with the same date and label

    @staticmethod
    def parse(stem: str) -> "RunName | None":
        m = _RUN.match(stem)
        if not m:
            return None
        return RunName(stem, m["date"], m["label"] or "", int(m["n"] or 1))


class ResultsFolder:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def names(self) -> list[RunName]:
        """Every run, newest first."""
        if not self._folder.is_dir():
            return []
        found = [RunName.parse(p.stem) for p in self._folder.iterdir() if p.suffix == ".json" and p.is_file()]
        return sorted((r for r in found if r), key=lambda r: (r.date, r.n), reverse=True)

    def load(self, run: str) -> dict[str, Any] | None:
        """The payload of the run with exactly this name, or None."""
        for path in self._folder.iterdir() if self._folder.is_dir() else []:
            if path.suffix == ".json" and path.stem == run:
                return json.loads(path.read_text(encoding="utf-8"))
        return None

    def latest(self, label: str) -> str | None:
        return next((r.run for r in self.names() if r.label == label), None)


def _metric(part: int | None, whole: int | None, value: float | None = None) -> dict[str, Any]:
    if value is None and part is not None and whole:
        value = part / whole
    return {"value": None if value is None else round(value, 3), "part": part, "whole": whole}


def proof_metrics(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The design's "RAG quality metrics" box, each as {value, part, whole} so the page can say "32 of 42"."""
    rows, o = payload["rows"], payload["summary"]["overall"]
    answerable = [r for r in rows if r["answerable"]]
    answered = [r for r in answerable if r["found"]]
    judged = any(r.get("verdict") for r in answered)
    by_search = [r for r in answered if r.get("route", "search") == "search" and r.get("recall_at_k") is not None]
    declined_right, declined_wrong = o["correct_declines"], o["false_declines"]
    faith = [r for r in rows if r.get("faithfulness") not in (None, "error")]  # a judge error is not a verdict
    precisions = [r["precision_at_k"] for r in answerable if r.get("precision_at_k") is not None]
    return {
        "accuracy": _metric(o["correct"], o["answerable"]) if judged else _metric(None, None),
        "wrong": _metric(o["wrong"], o["answerable"]) if judged else _metric(None, None),
        "false_declines": _metric(declined_wrong, o["answerable"]),
        "recall_at_k_search": _metric(None, len(by_search), mean([r["recall_at_k"] for r in by_search])),
        "mrr": _metric(None, None, o.get("mrr_rerank")),
        "key_facts": _metric(None, None, o.get("key_facts")),
        "citation_accuracy": _metric(o["citation_hits"], o["answered"]),
        "not_found_precision": _metric(declined_right, declined_right + declined_wrong),
        "not_found_recall": _metric(declined_right, o["unanswerable"]),
        "precision_at_k": _metric(None, len(precisions) or None, mean(precisions)),
        "faithfulness": _metric(sum(1 for r in faith if r["faithfulness"] == "faithful"), len(faith) or None),
        "latency_p50_s": _metric(None, None, o.get("latency_p50")),
        "latency_p95_s": _metric(None, None, o.get("latency_p95")),
    }


def slim_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    keep = ("id", "failure_type", "question", "outcome", "route", "fallback", "faithfulness", "ask_seconds",
            "read_ok", "rewritten_question")
    return [{k: r.get(k) for k in keep} for r in payload["rows"]]


def run_view(payload: dict[str, Any]) -> dict[str, Any]:
    return {"meta": payload["meta"], "summary": payload["summary"], "metrics": proof_metrics(payload),
            "rows": slim_rows(payload)}


def compare_view(a: dict[str, Any], b: dict[str, Any], regression_upto: int) -> dict[str, Any]:
    by_type = []
    for name, sb in b["summary"]["by_type"].items():
        sa = a["summary"]["by_type"].get(name, {})
        by_type.append({"failure_type": name, "n": sb["n"],
                        "a": {"correct": sa.get("correct"), "answerable": sa.get("answerable")},
                        "b": {"correct": sb["correct"], "answerable": sb["answerable"]}})
    changed = flips(a["rows"], b["rows"])
    for f in changed:
        f.pop("answer", None)
    regressions = [f for f in changed if f["worse"] and int(f["id"].lstrip("Qq")) <= regression_upto]
    return {
        "a": {"meta": a["meta"], "metrics": proof_metrics(a)},
        "b": {"meta": b["meta"], "metrics": proof_metrics(b)},
        "same_questions": [r["id"] for r in a["rows"]] == [r["id"] for r in b["rows"]],
        "by_type": by_type,
        "flips": changed,
        "regressions": regressions,
        "outcome_rank": RANK,
    }
