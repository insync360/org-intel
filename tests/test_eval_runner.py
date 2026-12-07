"""The evaluation runner, summary and report with a fake pipeline and judge (no models, no databases)."""

import json
from datetime import date
from pathlib import Path

from org_intel.evaluation.judge import CORRECT, PARTIAL, Verdict
from org_intel.evaluation.report import next_result_stem, write_results
from org_intel.evaluation.runner import evaluate, summarise
from org_intel.query.pipeline import Answer, Citation, Found
from org_intel.query.retriever import Candidate

QUESTIONS = [
    {"id": "Q01", "question": "How often are torque wrenches calibrated?", "answer": "Every 6 months or 5,000 cycles.",
     "must_contain": ["6 months", "5,000 cycles"], "source_docs": ["SOP-QA-004.pdf"], "failure_type": "doc_says",
     "answerable": True},
    {"id": "Q28", "question": "What is the tie-bolt torque for HX-4421?", "answer": "52 Nm (Rev B).",
     "must_contain": ["52 Nm"], "source_docs": ["SPEC-HX-4421_RevB.pdf"], "failure_type": "version",
     "answerable": True},
    {"id": "Q29", "question": "What sample size is used for incoming inspection?", "answer": "80 pieces per lot.",
     "must_contain": ["80"], "source_docs": ["SOP-QA-001_Rev2.pdf"], "failure_type": "version", "answerable": True},
    {"id": "Q36", "question": "What is the tie-bolt torque for HX-4471?", "answer": "Not found in the documents.",
     "must_contain": [], "source_docs": [], "failure_type": "unanswerable", "answerable": False},
]


def _cand(source: str, i: int) -> Candidate:
    return Candidate(id=f"{source}-{i}", text="t", source=source, doc_no="D", title="T", version="1", page=1,
                     doc_type="sop", access_level="internal", found_by="hybrid")


class FakePipeline:
    """Retrieval order puts the right document 2nd; the reranker moves it to 1st."""

    def __init__(self) -> None:
        self.access_levels: list[str | None] = []
        self.histories: list[list] = []
        self.searched: list[str] = []

    def find_candidates(self, question: str, access_level: str) -> Found:
        self.searched.append(question)
        right = {"How often": "SOP-QA-004.pdf", "HX-4421": "SPEC-HX-4421_RevB.pdf", "sample": "SOP-QA-001_Rev2.pdf"}
        source = next((s for key, s in right.items() if key in question), None)
        if source is None:
            return Found(["HX-4471"], ["HX-4471"], [])
        return Found([], [], [_cand("noise.pdf", 0), _cand(source, 1), _cand("other.pdf", 2)])

    def rerank_all(self, question: str, candidates: list[Candidate]) -> list[Candidate]:
        if not candidates:
            return []
        for score, c in zip([-1.0, -2.0, -3.0], [candidates[1], candidates[0], candidates[2]]):
            c.rerank_score = score
        return sorted(candidates, key=lambda c: -c.rerank_score)

    def ask(self, question: str, access_level: str | None = None, history=None) -> Answer:
        self.access_levels.append(access_level)
        self.histories.append(list(history or []))
        if question == "And the torque?" and history:  # M8: a follow-up the fake "rewrites"
            cite = Citation(1, "SPEC-HX-4421_RevB.pdf", "SPEC-HX-4421", "B", 1, "Spec", "Torque 52 Nm")
            a = Answer(question, True, "52 Nm [1]", [cite])
            a.rewritten_question = "What is the tie-bolt torque for HX-4421?"
            return a
        if "HX-4471" in question:
            return Answer(question, False, "Not found in the documents.", declined_reason="unknown_id")
        if "sample" in question:  # a false decline
            return Answer(question, False, "Not found in the documents.", declined_reason="low_score")
        if "HX-4421" in question:
            cite = Citation(1, "SPEC-HX-4421_RevB.pdf", "SPEC-HX-4421", "B", 1, "Spec", "Torque 52 Nm")
            return Answer(question, True, "52 Nm [1]", [cite])
        cite = Citation(1, "SOP-QA-004.pdf", "SOP-QA-004", "4", 1, "Cal", "6 months")
        return Answer(question, True, "Every 6 months [1]", [cite])


class FakeJudge:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def judge(self, question: str, reference: str, answer: str) -> Verdict:
        self.calls.append(question)
        return Verdict(CORRECT, "same") if "52 Nm" in answer else Verdict(PARTIAL, "5,000 cycles missing")


def _run(judge=None):
    pipeline = FakePipeline()
    return evaluate(QUESTIONS, pipeline, judge, "confidential", k=5), pipeline


def test_rows_score_retrieval_answers_and_declines() -> None:
    judge = FakeJudge()
    rows, pipeline = _run(judge)
    q01, q28, q29, q36 = rows

    assert (q01.recall_at_k, q01.mrr_hybrid, q01.mrr_rerank) == (1.0, 0.5, 1.0)  # reranker moved it up
    assert q01.key_facts == 0.5 and q01.citation_hit is True
    assert (q01.verdict, q01.outcome) == (PARTIAL, PARTIAL)
    assert (q28.verdict, q28.outcome) == (CORRECT, CORRECT)
    assert q29.outcome == "false_decline" and q29.key_facts == 0.0 and q29.reason == "declined (low_score)"
    assert q36.outcome == "correct_decline" and q36.recall_at_k is None
    assert judge.calls == [QUESTIONS[0]["question"], QUESTIONS[1]["question"]]  # only answered + answerable
    assert pipeline.access_levels == ["confidential"] * 4


def test_without_judge_nothing_is_judged() -> None:
    rows, _ = _run(judge=None)
    assert all(r.verdict is None for r in rows)
    assert rows[0].outcome == "not_judged"


def test_summary_overall_and_per_type() -> None:
    rows, _ = _run(FakeJudge())
    summary = summarise(rows)
    o = summary["overall"]
    assert (o["n"], o["answerable"], o["unanswerable"]) == (4, 3, 1)
    assert (o["correct"], o["partial"], o["false_declines"], o["correct_declines"]) == (1, 1, 1, 1)
    assert o["accuracy"] == round(1 / 3, 3)
    assert o["false_decline_rate"] == round(1 / 3, 3) and o["correct_decline_rate"] == 1.0
    assert list(summary["by_type"]) == ["doc_says", "version", "unanswerable"]
    version = summary["by_type"]["version"]
    assert (version["n"], version["correct"], version["false_declines"]) == (2, 1, 1)
    assert summary["by_type"]["unanswerable"]["recall_at_k"] is None


def test_report_files_and_no_overwrite(tmp_path: Path) -> None:
    rows, _ = _run(FakeJudge())
    summary = summarise(rows)
    meta = {"git_commit": "abc123", "access_level": "confidential", "k": 5, "judge_model": "fake-judge"}
    day = date(2026, 12, 6)

    json1, md1 = write_results(tmp_path, rows, summary, meta, day)
    json2, _ = write_results(tmp_path, rows, summary, meta, day)

    assert (json1.name, md1.name, json2.name) == ("2026-12-06.json", "2026-12-06.md", "2026-12-06-2.json")
    data = json.loads(json1.read_text(encoding="utf-8"))
    assert data["meta"]["run"] == "2026-12-06"
    assert [r["outcome"] for r in data["rows"]] == ["partial", "correct", "false_decline", "correct_decline"]
    md = md1.read_text(encoding="utf-8")
    assert "**1/3**" in md  # accuracy headline
    assert "| version | 2 |" in md
    assert "| Routes used | search 4 |" in md
    assert "**Q01** `doc_says` **partial** (route `search`)" in md and "why: 5,000 cycles missing" in md
    assert "Q28" not in md.split("## Not right")[1]  # correct answers are not in the to-do list


def test_report_says_judge_off(tmp_path: Path) -> None:
    rows, _ = _run(judge=None)
    _, md = write_results(tmp_path, rows, summarise(rows), {"judge_model": None, "k": 5}, date(2026, 1, 1))
    assert "n/a: judge off" in md.read_text(encoding="utf-8")


def test_next_result_stem(tmp_path: Path) -> None:
    day = date(2026, 12, 6)
    assert next_result_stem(tmp_path, day).name == "2026-12-06"
    (tmp_path / "2026-12-06.json").write_text("{}")
    (tmp_path / "2026-12-06-2.json").write_text("{}")
    assert next_result_stem(tmp_path, day).name == "2026-12-06-3"
    assert next_result_stem(tmp_path, day, "router-on").name == "2026-12-06-router-on"


# --- M8: follow-up questions ----------------------------------------------------------------------

FOLLOW_UP = {"id": "Q48", "question": "And the torque?", "answer": "52 Nm.", "must_contain": ["52 Nm"],
             "source_docs": ["SPEC-HX-4421_RevB.pdf"], "failure_type": "follow_up", "answerable": True,
             "history": [{"question": "Tell me about HX-4421", "answer": "A plate heat exchanger."}],
             "read_as": ["HX-4421", "torque"]}


def test_follow_up_sends_history_and_scores_the_rewritten_question() -> None:
    from org_intel.evaluation.runner import evaluate_question
    pipeline, judge = FakePipeline(), FakeJudge()

    row = evaluate_question(FOLLOW_UP, pipeline, judge, "confidential", k=5)

    assert [(t.question, t.answer) for t in pipeline.histories[0]] == [("Tell me about HX-4421", "A plate heat exchanger.")]
    assert row.rewritten_question == "What is the tie-bolt torque for HX-4421?"
    assert pipeline.searched == ["What is the tie-bolt torque for HX-4421?"]  # retrieval scored on the rewrite
    assert row.recall_at_k == 1.0 and row.outcome == "correct"
    assert row.read_ok is True
    assert judge.calls[0].startswith('(Earlier in the conversation: User: "Tell me about HX-4421"')
    assert judge.calls[0].endswith("And the torque?")


def test_memory_off_sends_no_history() -> None:
    from org_intel.evaluation.runner import evaluate_question
    pipeline = FakePipeline()
    row = evaluate_question(FOLLOW_UP, pipeline, None, "confidential", k=5, memory=False)
    assert pipeline.histories == [[]]
    assert row.rewritten_question is None
    assert row.read_ok is False  # "And the torque?" alone does not name HX-4421
    assert row.history  # still recorded in the results, so the scorecard shows what was asked


def test_read_ok() -> None:
    from org_intel.evaluation.runner import read_ok
    assert read_ok("When does the Lakeside Fasteners contract end?", ["lakeside"]) is True
    assert read_ok("When does it end?", ["Lakeside"]) is False
    assert read_ok("anything", None) is None
