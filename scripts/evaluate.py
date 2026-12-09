"""Run the golden questions and write a scorecard to eval/results/<date>.md (+ .json with every detail).

    .venv\\Scripts\\python scripts\\evaluate.py                          # all golden questions, with the LLM judge
    .venv\\Scripts\\python scripts\\evaluate.py --ids Q01,Q28 --no-judge  # quick check: retrieval + key facts only
    .venv\\Scripts\\python scripts\\evaluate.py --router off             # M5 behaviour on today's data (A/B test)
    .venv\\Scripts\\python scripts\\evaluate.py --memory off             # follow-ups asked without their history (M8)
    .venv\\Scripts\\python scripts\\evaluate.py --no-cache --no-judge    # latency p50/p95 with real model calls (M8)

Results go to eval/results/<date>-router-<on|off>.md (+ .json). Compare two runs with scripts/compare_runs.py.

Needs the databases (./dev.ps1 up), ingested documents (./dev.ps1 ingest) and the NVIDIA key.
All model calls are cached, so re-running unchanged questions is fast and free.
"""

import argparse
from pathlib import Path
import subprocess
import sys
import time

import yaml

from org_intel.clients.nvidia import build_nvidia_clients
from org_intel.config.settings import get_nvidia_settings
from org_intel.evaluation.judge import FaithfulnessJudge, LlmJudge
from org_intel.evaluation.report import write_results
from org_intel.evaluation.runner import Row, evaluate, summarise
from org_intel.query.factory import build_query_app


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--golden", type=Path,
                        help="another question set, e.g. eval/golden-manuals.yaml (default: evaluation.golden_path)")
    parser.add_argument("--ids", help="comma-separated question ids, e.g. Q01,Q17 (default: all)")
    parser.add_argument("--no-judge", action="store_true", help="skip the LLM judge (retrieval + key facts only)")
    parser.add_argument("--access", help="access level to ask with (default: evaluation.access_level in config)")
    parser.add_argument("--router", choices=["on", "off"],
                        help="route questions to SQL / summaries (default: routing.enabled in config)")
    parser.add_argument("--memory", choices=["on", "off"], default="on",
                        help="send follow-ups their earlier turns (default on; off = the A/B test for memory)")
    parser.add_argument("--no-cache", action="store_true",
                        help="the pipeline calls the models for real (latency p50/p95); judges still use the cache")
    return parser.parse_args()


def git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True)
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def show(row: Row) -> None:
    mark = "ok " if row.outcome in ("correct", "correct_decline") else "-- " if row.outcome == "not_judged" else "!! "
    recall = "" if row.recall_at_k is None else f"recall={row.recall_at_k:.2f} "
    print(f"{mark}{row.id} {row.failure_type:<15} {row.outcome:<22} {row.route:<8} {recall}{row.seconds:5.1f}s")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args()
    app = build_query_app(routing=None if args.router is None else args.router == "on", read_cache=not args.no_cache)
    cfg = app.config.evaluation
    golden = args.golden or cfg.golden_path
    questions = yaml.safe_load(golden.read_text(encoding="utf-8"))["questions"]
    if args.ids:
        wanted = {i.strip().upper() for i in args.ids.split(",")}
        questions = [q for q in questions if q["id"] in wanted]
        if not questions:
            print(f"No golden questions match {args.ids}")
            return 1

    # Judges always read the cache, so a --no-cache run doesn't re-grade answers that didn't change
    judge_clients = build_nvidia_clients(get_nvidia_settings()) if args.no_cache else app.clients
    judge = None if args.no_judge else LlmJudge(getattr(judge_clients, cfg.judge_model), cfg.judge_max_tokens,
                                                 cfg.judge_retry_max_tokens)
    faith = None if args.no_judge else FaithfulnessJudge(getattr(judge_clients, cfg.faithfulness_model),
                                                          cfg.faithfulness_max_tokens, cfg.faithfulness_retry_options)
    access = args.access or cfg.access_level
    nvidia = get_nvidia_settings()
    meta = {
        "git_commit": git_commit(),
        "access_level": access,
        "k": cfg.k,
        "judge_model": None if judge is None else getattr(nvidia, f"{cfg.judge_model}_model"),
        "llm_model": nvidia.llm_model,
        "embed_model": nvidia.embed_model,
        "rerank_model": nvidia.rerank_model,
        "top_k": app.config.retrieval.top_k,
        "top_n": app.config.retrieval.top_n,
        "decline_threshold": app.config.retrieval.decline_threshold,
        "questions": len(questions),
        "golden": golden.as_posix(),
        "routing": "on" if app.pipeline.routing_on else "off",
        "memory": args.memory,
        "cache": "off" if args.no_cache else "on",
    }

    print(f"Evaluating {len(questions)} questions as '{access}' (judge: {meta['judge_model'] or 'off'}, "
          f"router: {meta['routing']})\n")
    start = time.perf_counter()
    try:
        rows = evaluate(questions, app.pipeline, judge, access, cfg.k, progress=show, memory=args.memory == "on",
                        faith=faith)
    finally:
        app.store.close()
    summary = summarise(rows)
    meta["seconds"] = round(time.perf_counter() - start, 1)
    meta["api_calls"] = {"new": app.clients.cache.misses, "cached": app.clients.cache.hits,
                         "retries": app.clients.poster.retries}
    label = ("" if golden == cfg.golden_path else f"{golden.stem}-") + f"router-{meta['routing']}" + ("-memory-off" if args.memory == "off" else "") +         ("-no-cache" if args.no_cache else "")
    json_path, md_path = write_results(cfg.results_dir, rows, summary, meta, label=label)

    o = summary["overall"]
    print(f"\nCorrect {o['correct']}/{o['answerable']}  partial {o['partial']}  wrong {o['wrong']}  "
          f"false declines {o['false_declines']}  correct declines {o['correct_declines']}/{o['unanswerable']}")
    print(f"Faithful {o['faithful']}/{o['faith_checked']}  precision@{cfg.k} {o['precision_at_k']}  "
          f"latency p50 {o['latency_p50']} s  p95 {o['latency_p95']} s (cache {meta['cache']})")
    print(f"Took {meta['seconds']} s; API calls: {meta['api_calls']['new']} new, {meta['api_calls']['cached']} cached, "
          f"{meta['api_calls']['retries']} retries after 429/5xx")
    print(f"Scorecard: {md_path}\nDetails:   {json_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
