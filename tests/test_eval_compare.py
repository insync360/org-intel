"""Comparing two evaluation runs: side-by-side table, flips, regressions on the frozen set."""

from org_intel.evaluation.compare import compare_markdown, flips


def _row(qid: str, outcome: str, failure_type: str = "numbers", route: str = "search") -> dict:
    return {"id": qid, "outcome": outcome, "failure_type": failure_type, "route": route, "question": f"{qid}?",
            "answer": "a", "reason": ""}


def _summary(correct: int, false_declines: int) -> dict:
    group = {"n": 3, "answerable": 3, "correct": correct, "partial": 0, "wrong": 0, "false_declines": false_declines,
             "unanswerable": 0, "correct_declines": 0, "routes": {"search": 3}}
    return {"overall": group, "by_type": {"numbers": group}}


def _run(name: str, routing: str, rows: list[dict], correct: int, false_declines: int) -> dict:
    return {"meta": {"run": name, "routing": routing, "git_commit": "abc", "questions": len(rows)},
            "summary": _summary(correct, false_declines), "rows": rows}


A = _run("off", "off", [_row("Q12", "correct"), _row("Q26", "false_decline"), _row("Q41", "false_decline")], 1, 2)
B = _run("on", "on", [_row("Q12", "partial", route="sql"), _row("Q26", "correct", route="sql"),
                      _row("Q41", "correct", route="sql")], 2, 0)


def test_flips_know_better_and_worse() -> None:
    changed = {f["id"]: f for f in flips(A["rows"], B["rows"])}
    assert set(changed) == {"Q12", "Q26", "Q41"}
    assert changed["Q12"]["worse"] and changed["Q26"]["better"] and changed["Q41"]["better"]


def test_markdown_lists_regressions_on_the_frozen_set_only() -> None:
    md = compare_markdown(A, B, regression_upto=40)
    assert "| numbers | 3 | 1/3 → **2/3** |" in md
    regressions = md.split("## Regressions on Q01–Q40 (1)")[1].split("##")[0]
    assert "**Q12**" in regressions and "correct → **partial**" in regressions
    better = md.split("## Better in B (2)")[1].split("##")[0]
    assert "**Q26**" in better and "**Q41**" in better


def test_no_regressions_says_so() -> None:
    md = compare_markdown(A, A, regression_upto=40)
    assert "None: every regression-set question" in md
