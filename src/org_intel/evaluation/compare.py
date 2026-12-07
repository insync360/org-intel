"""Compare two evaluation runs (e.g. router off vs on, same data): per-type tables side by side,
which questions flipped, and regressions on the frozen regression set."""

from typing import Any

# How good an outcome is: higher is better. A drop on a regression question is a regression.
RANK = {"correct": 3, "correct_decline": 3, "partial": 2, "not_judged": 2, "false_decline": 1,
        "wrong": 0, "error": 0, "answered_unanswerable": 0}


def _q_number(question_id: str) -> int:
    return int(question_id.lstrip("Qq"))


def _cell(a: Any, b: Any) -> str:
    return f"{a} → **{b}**" if a != b else f"{a}"


def _frac(part: int, whole: int) -> str:
    return "-" if not whole else f"{part}/{whole}"


def _pair(o: dict[str, Any]) -> str:
    """Latency "p50 / p95"; "-" for runs from before M8 Part C."""
    if o.get("latency_p50") is None:
        return "-"
    return f"{o['latency_p50']} / {o['latency_p95']}"


def flips(a_rows: list[dict], b_rows: list[dict]) -> list[dict[str, Any]]:
    """Questions whose outcome changed between run A and run B."""
    before = {r["id"]: r for r in a_rows}
    changed = []
    for r in b_rows:
        old = before.get(r["id"])
        if old and old["outcome"] != r["outcome"]:
            delta = RANK.get(r["outcome"], 0) - RANK.get(old["outcome"], 0)
            changed.append({"id": r["id"], "failure_type": r["failure_type"], "before": old["outcome"],
                            "after": r["outcome"], "route": r.get("route", "search"), "better": delta > 0,
                            "worse": delta < 0, "question": r["question"], "answer": r["answer"],
                            "reason": r.get("reason", "")})
    return changed


def compare_markdown(a: dict[str, Any], b: dict[str, Any], regression_upto: int) -> str:
    """`a` and `b` are the JSON payloads written by evaluation/report.py."""
    ma, mb = a["meta"], b["meta"]
    oa, ob = a["summary"]["overall"], b["summary"]["overall"]
    lines = [
        f"# Comparison: `{ma.get('run')}` (A) vs `{mb.get('run')}` (B)",
        "",
        f"A: router **{ma.get('routing', 'off')}**, git `{ma.get('git_commit')}`.  "
        f"B: router **{mb.get('routing', 'off')}**, git `{mb.get('git_commit')}`.  Same golden set: "
        f"{ma.get('questions')} vs {mb.get('questions')} questions.",
        "",
        "## Headline (A → B)",
        "",
        "| measure | A → B |",
        "|---|---|",
        f"| Correct | {_cell(_frac(oa['correct'], oa['answerable']), _frac(ob['correct'], ob['answerable']))} |",
        f"| Partial | {_cell(oa['partial'], ob['partial'])} |",
        f"| Wrong | {_cell(oa['wrong'], ob['wrong'])} |",
        f"| False declines | {_cell(oa['false_declines'], ob['false_declines'])} |",
        f"| Correct declines | {_cell(_frac(oa['correct_declines'], oa['unanswerable']), _frac(ob['correct_declines'], ob['unanswerable']))} |",
        f"| Precision@k | {_cell(oa.get('precision_at_k', '-'), ob.get('precision_at_k', '-'))} |",
        f"| Faithful | {_cell(_frac(oa.get('faithful', 0), oa.get('faith_checked', 0)), _frac(ob.get('faithful', 0), ob.get('faith_checked', 0)))} |",
        f"| Latency p50 / p95 (s; cache {ma.get('cache', 'on')} → {mb.get('cache', 'on')}) | "
        f"{_cell(_pair(oa), _pair(ob))} |",
        "",
        "## Per failure type (A → B)",
        "",
        "| failure type | n | correct | partial | wrong | false declines | correct declines | routes in B |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, sb in b["summary"]["by_type"].items():
        sa = a["summary"]["by_type"].get(name)
        if sa is None:
            continue
        routes = ", ".join(f"{k} {v}" for k, v in sb.get("routes", {}).items())
        lines.append(
            f"| {name} | {sb['n']} | {_cell(_frac(sa['correct'], sa['answerable']), _frac(sb['correct'], sb['answerable']))} "
            f"| {_cell(sa['partial'], sb['partial'])} | {_cell(sa['wrong'], sb['wrong'])} "
            f"| {_cell(sa['false_declines'], sb['false_declines'])} "
            f"| {_cell(_frac(sa['correct_declines'], sa['unanswerable']), _frac(sb['correct_declines'], sb['unanswerable']))} "
            f"| {routes} |")

    changed = flips(a["rows"], b["rows"])
    better = [f for f in changed if f["better"]]
    worse = [f for f in changed if f["worse"]]
    regressions = [f for f in worse if _q_number(f["id"]) <= regression_upto]
    lines += ["", f"## Better in B ({len(better)})", ""]
    lines += [f"- **{f['id']}** `{f['failure_type']}` {f['before']} → **{f['after']}** (route `{f['route']}`): "
              f"{f['question']}" for f in better] or ["None."]
    lines += ["", f"## Regressions on Q01–Q{regression_upto:02d} ({len(regressions)})", ""]
    lines += [_worse_line(f) for f in regressions] or ["None: every regression-set question is as good as in A or better."]
    other_worse = [f for f in worse if f not in regressions]
    lines += ["", f"## Worse in B, new questions ({len(other_worse)})", ""]
    lines += [_worse_line(f) for f in other_worse] or ["None."]
    sideways = [f for f in changed if not f["better"] and not f["worse"]]
    if sideways:
        lines += ["", f"## Changed, same rank ({len(sideways)})", ""]
        lines += [f"- **{f['id']}** {f['before']} → {f['after']} (route `{f['route']}`)" for f in sideways]
    return "\n".join(lines) + "\n"


def _worse_line(f: dict[str, Any]) -> str:
    answer = " ".join(str(f["answer"]).split())[:200]
    why = f"; why: {f['reason']}" if f["reason"] else ""
    return (f"- **{f['id']}** `{f['failure_type']}` {f['before']} → **{f['after']}** (route `{f['route']}`): "
            f"{f['question']}\n  - got: {answer}{why}")
