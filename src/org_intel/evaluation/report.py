"""Write a run's results: full JSON (every row) and a readable markdown scorecard."""

import json
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

from org_intel.evaluation.runner import Row


def next_result_stem(results_dir: Path, day: date, label: str = "") -> Path:
    """eval/results/2026-12-06[-label], then …-2, -3: old results are never overwritten."""
    name = f"{day.isoformat()}-{label}" if label else day.isoformat()
    base = results_dir / name
    if not base.with_suffix(".json").exists():
        return base
    n = 2
    while (results_dir / f"{name}-{n}.json").exists():
        n += 1
    return results_dir / f"{name}-{n}"


def routes_text(routes: dict[str, int]) -> str:
    return ", ".join(f"{name} {count}" for name, count in routes.items()) or "-"


def _num(value: float | None, digits: int = 2) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def _frac(part: int, whole: int) -> str:
    return "-" if whole == 0 else f"{part}/{whole}"


def accuracy_line(o: dict[str, Any], judged: bool) -> str:
    if not judged:
        return "| Answer accuracy (judge: correct) | n/a: judge off (`--no-judge`) |"
    return (f"| Answer accuracy (judge: correct) | **{_frac(o['correct'], o['answerable'])}** "
            f"(partial {o['partial']}, wrong {o['wrong']}, judge errors {o['judge_errors']}) |")


def faithfulness_line(o: dict[str, Any]) -> str:
    if not o.get("faith_checked"):
        return "| Faithful (every claim in the sources given) | n/a: judge off |"
    return (f"| Faithful (every claim in the sources given) | **{_frac(o['faithful'], o['faith_checked'])}** "
            f"(partly {o['partly_faithful']}, unfaithful {o['unfaithful']}, judge errors {o.get('faith_errors', 0)}) |")


def latency_line(o: dict[str, Any], meta: dict[str, Any]) -> str:
    cache = meta.get("cache", "on")
    retries = meta.get("api_calls", {}).get("retries")
    note = "real model calls" if cache == "off" else "answers from the cache: not real latency"
    extra = f", {retries} retries after 429/5xx" if retries else ""
    return f"| Latency per question p50 / p95 | {_num(o.get('latency_p50'), 1)} s / {_num(o.get('latency_p95'), 1)} s ({note}{extra}) |"


def scorecard_markdown(summary: dict[str, Any], rows: list[Row], meta: dict[str, Any]) -> str:
    o = summary["overall"]
    k = meta.get("k", 5)
    lines = [
        f"# Evaluation {meta.get('run', '')}",
        "",
        f"{o['n']} questions ({o['answerable']} answerable, {o['unanswerable']} unanswerable).  "
        f"Access level `{meta.get('access_level')}`.  Judge: `{meta.get('judge_model') or 'off'}`.  "
        f"Router: **{meta.get('routing', 'off')}**.  Memory: **{meta.get('memory', 'on')}**.  "
        f"Cache: **{meta.get('cache', 'on')}**.  Git `{meta.get('git_commit', '?')}`.",
        "",
        "## Headline",
        "",
        "| measure | value |",
        "|---|---|",
        accuracy_line(o, judged=bool(meta.get("judge_model"))),
        f"| Recall@{k} | {_num(o['recall_at_k'])} |",
        f"| Precision@{k} (share of the passages read that come from a right document) | {_num(o.get('precision_at_k'))} |",
        f"| MRR without → with reranker | {_num(o['mrr_hybrid'])} → {_num(o['mrr_rerank'])} |",
        f"| Key facts present | {_num(o['key_facts'])} |",
        f"| Citation points to a right document | {_frac(o['citation_hits'], o['answered'])} |",
        faithfulness_line(o),
        latency_line(o, meta),
        f"| Correct declines (unanswerable said \"not found\") | {_frac(o['correct_declines'], o['unanswerable'])} |",
        f"| False declines (answerable said \"not found\") | {_frac(o['false_declines'], o['answerable'])} |",
        f"| Routes used | {routes_text(o.get('routes', {}))} |",
        *([f"| Follow-ups read correctly (rewrite names what they refer to) | {_frac(o['read_ok'], o['follow_ups'])} |"]
          if o.get("follow_ups") else []),
        "",
        "## Scorecard per failure type",
        "",
        f"| failure type | n | recall@{k} | MRR hybrid | MRR rerank | correct | partial | wrong "
        "| key facts | cites ok | false declines | correct declines | routes |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, s in summary["by_type"].items():
        lines.append(
            f"| {name} | {s['n']} | {_num(s['recall_at_k'])} | {_num(s['mrr_hybrid'])} | {_num(s['mrr_rerank'])} "
            f"| {_frac(s['correct'], s['answerable'])} | {s['partial']} | {s['wrong']} | {_num(s['key_facts'])} "
            f"| {_frac(s['citation_hits'], s['answered'])} | {_frac(s['false_declines'], s['answerable'])} "
            f"| {_frac(s['correct_declines'], s['unanswerable'])} | {routes_text(s.get('routes', {}))} |"
        )
    problems = [r for r in rows if r.outcome not in ("correct", "correct_decline", "not_judged")]
    lines += ["", f"## Not right ({len(problems)}): the to-do list", ""]
    if not problems:
        lines.append("Everything correct.")
    for r in problems:
        answer = " ".join(r.answer.split())
        lines += [
            f"- **{r.id}** `{r.failure_type}` **{r.outcome}** (route `{r.route}`"
            f"{f', fallback {r.fallback}' if r.fallback else ''}): {r.question}",
            *([f"  - read as: {r.rewritten_question}"] if r.rewritten_question else []),
            f"  - expected: {r.reference}",
            f"  - got: {answer[:300]}{'…' if len(answer) > 300 else ''}",
        ]
        if r.reason:
            lines.append(f"  - why: {r.reason}")
    unfaithful = [r for r in rows if r.faithfulness in ("partly", "unfaithful")]
    if unfaithful:
        lines += ["", f"## Claims without a source ({len(unfaithful)})", ""]
        for r in unfaithful:
            lines.append(f"- **{r.id}** {r.faithfulness} (route `{r.route}`): " + "; ".join(r.unsupported)[:300])
    return "\n".join(lines) + "\n"


def write_results(
    results_dir: Path, rows: list[Row], summary: dict[str, Any], meta: dict[str, Any], day: date | None = None,
    label: str = "",
) -> tuple[Path, Path]:
    results_dir.mkdir(parents=True, exist_ok=True)
    stem = next_result_stem(results_dir, day or date.today(), label)
    meta = {**meta, "run": stem.name}
    json_path, md_path = stem.with_suffix(".json"), stem.with_suffix(".md")
    payload = {"meta": meta, "summary": summary, "rows": [{**asdict(r), "outcome": r.outcome} for r in rows]}
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    md_path.write_text(scorecard_markdown(summary, rows, meta), encoding="utf-8", newline="\n")
    return json_path, md_path
