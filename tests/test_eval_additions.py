"""M8 Part C eval additions: precision@k, percentiles, the faithfulness judge, latency timing, cache-off."""

import httpx
import pytest

from org_intel.clients.cache import DiskCache
from org_intel.clients.http import CachedPoster
from org_intel.evaluation.judge import (ERROR, FAITHFUL, PARTLY, UNFAITHFUL, FaithfulnessJudge, Faithfulness,
                                        parse_faithfulness)
from org_intel.evaluation.metrics import percentile, precision_at_k
from org_intel.evaluation.runner import evaluate, summarise
from tests.test_eval_runner import QUESTIONS, FakeJudge, FakePipeline


def test_precision_at_k() -> None:
    assert precision_at_k(["a", "b", "a", "c", "d", "a"], ["a"], 5) == 0.4  # 2 of the top 5
    assert precision_at_k(["a", "a"], ["a"], 5) == 1.0  # fewer than k: divided by how many there are
    assert precision_at_k(["x", "y"], ["a"], 5) == 0.0
    assert precision_at_k([], ["a"], 5) == 0.0


def test_percentile_nearest_rank() -> None:
    values = list(range(1, 21))
    assert (percentile(values, 0.5), percentile(values, 0.95), percentile(values, 1.0)) == (10, 19, 20)
    assert percentile([3.0], 0.95) == 3.0 and percentile([], 0.5) is None


@pytest.mark.parametrize(("raw", "verdict", "unsupported"), [
    ('{"verdict": "faithful", "unsupported": []}', FAITHFUL, ()),
    ('```json\n{"verdict": "Partly", "unsupported": ["the 6-month interval"]}\n```', PARTLY, ("the 6-month interval",)),
    ('<think>x</think> {"verdict": "unfaithful", "unsupported": "52 Nm"}', UNFAITHFUL, ("52 Nm",)),
    ("I think it is fine", ERROR, None),
])
def test_parse_faithfulness(raw: str, verdict: str, unsupported) -> None:
    result = parse_faithfulness(raw)
    assert result.verdict == verdict
    if unsupported is not None:
        assert result.unsupported == unsupported


class EchoLLM:
    def __init__(self, reply: str) -> None:
        self.reply, self.prompts = reply, []

    def chat(self, messages, **options):
        self.prompts.append(messages[0].content)
        return self.reply


def test_faithfulness_judge_sees_the_exact_sources() -> None:
    llm = EchoLLM('{"verdict": "faithful", "unsupported": []}')
    result = FaithfulnessJudge(llm, 100).check("Torque?", ["[1] SPEC-HX-4421 Rev B, page 1\nTorque 52 Nm"], "52 Nm [1]")
    assert result.verdict == FAITHFUL and "[1] SPEC-HX-4421 Rev B, page 1\nTorque 52 Nm" in llm.prompts[0]


def test_faithfulness_without_sources_is_an_error_not_a_call() -> None:
    llm = EchoLLM("never")
    assert FaithfulnessJudge(llm, 100).check("q", [], "a").verdict == ERROR and llm.prompts == []


class FakeFaith:
    def __init__(self) -> None:
        self.calls = []

    def check(self, question, evidence, answer):
        self.calls.append(answer)
        return Faithfulness(FAITHFUL) if "52 Nm" in answer else Faithfulness(PARTLY, ("5,000 cycles",))


def test_runner_adds_precision_faithfulness_and_latency() -> None:
    faith = FakeFaith()
    rows = evaluate(QUESTIONS, FakePipeline(), FakeJudge(), "confidential", k=5, faith=faith)
    q01, q28, q29, q36 = rows
    assert q01.precision_at_k == pytest.approx(1 / 3)  # 1 right passage of the 3 found
    assert (q01.faithfulness, q01.unsupported) == (PARTLY, ["5,000 cycles"])
    assert q28.faithfulness == FAITHFUL
    assert q29.faithfulness is None and q36.faithfulness is None  # declined: nothing to check
    assert faith.calls == ["Every 6 months [1]", "52 Nm [1]"]
    assert all(r.ask_seconds <= r.seconds for r in rows)

    o = summarise(rows)["overall"]
    assert (o["faith_checked"], o["faithful"], o["partly_faithful"], o["unfaithful"]) == (2, 1, 1, 0)
    assert o["precision_at_k"] == pytest.approx(1 / 3, abs=0.001)


def test_only_ask_is_timed() -> None:
    import time

    class SlowPipeline(FakePipeline):
        def ask(self, question, access_level=None, history=None):
            time.sleep(0.05)
            return super().ask(question, access_level, history)

    class SlowJudge(FakeJudge):
        def judge(self, question, reference, answer):
            time.sleep(0.1)
            return super().judge(question, reference, answer)

    rows = evaluate(QUESTIONS[:2], SlowPipeline(), SlowJudge(), "confidential", k=5)
    assert all(0.04 <= r.ask_seconds < 0.1 for r in rows), [r.ask_seconds for r in rows]  # the judge's 0.1 s is not in it
    assert all(r.seconds >= r.ask_seconds + 0.09 for r in rows), [(r.ask_seconds, r.seconds) for r in rows]
    o = summarise(rows)["overall"]
    assert 0.04 <= o["latency_p50"] <= o["latency_p95"] < 0.1


def test_cache_off_still_saves_and_counts_retries(tmp_path) -> None:
    calls = []

    def server(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(429) if len(calls) == 2 else httpx.Response(200, json={"n": len(calls)})

    cache = DiskCache(tmp_path)
    on = CachedPoster(httpx.Client(transport=httpx.MockTransport(server)), cache, 3, 0.0, sleep=lambda s: None)
    assert on.post("https://fake/x", {"a": 1}) == {"n": 1}
    assert on.post("https://fake/x", {"a": 1}) == {"n": 1} and len(calls) == 1  # from the cache

    off = CachedPoster(httpx.Client(transport=httpx.MockTransport(server)), cache, 3, 0.0, sleep=lambda s: None,
                       read_cache=False)
    assert off.post("https://fake/x", {"a": 1}) == {"n": 3}  # real call (one 429 first)
    assert off.retries == 1 and len(calls) == 3 and cache.misses == 2  # 1 first call + 1 real call
    assert on.post("https://fake/x", {"a": 1}) == {"n": 3}  # the fresh answer was saved


def test_faithfulness_retries_once_with_the_retry_options() -> None:
    class EmptyThenGood:
        def __init__(self) -> None:
            self.options = []

        def chat(self, messages, **options):
            self.options.append(options)
            return "" if len(self.options) == 1 else '{"verdict": "faithful", "unsupported": []}'

    llm = EmptyThenGood()
    off = {"chat_template_kwargs": {"enable_thinking": False}}
    assert FaithfulnessJudge(llm, 100, off).check("q", ["[1] x"], "a").verdict == FAITHFUL
    assert llm.options[0] == {"temperature": 0, "max_tokens": 100}
    assert llm.options[1] == {"temperature": 0, "max_tokens": 100, **off}


def test_judge_errors_are_counted_apart() -> None:
    class ErrorFaith:
        def check(self, question, evidence, answer):
            return Faithfulness(ERROR, ("unreadable judge reply: ",))

    o = summarise(evaluate(QUESTIONS, FakePipeline(), FakeJudge(), "confidential", k=5, faith=ErrorFaith()))["overall"]
    assert (o["faith_checked"], o["faithful"], o["faith_errors"]) == (2, 0, 2)
