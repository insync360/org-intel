"""Ask one question from the command line; prints the answer, its citations and what happened inside.

    .venv\\Scripts\\python scripts\\ask.py "What is the tie-bolt torque for HX-4421?"
    .venv\\Scripts\\python scripts\\ask.py "Which supplier contracts have no warranty clause?" --access confidential

Needs the databases running (./dev.ps1 up), ingested documents (./dev.ps1 ingest) and the NVIDIA key.
"""

import argparse
import sys

from org_intel.query.factory import build_query_app
from org_intel.query.pipeline import Answer


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("question")
    parser.add_argument("--access", help="access level of the person asking (default: from config)")
    return parser.parse_args()


def print_answer(a: Answer) -> None:
    print(f"\nQ: {a.question}\n")
    print(a.answer)
    if a.declined_reason:
        print(f"\n(declined: {a.declined_reason})")
    for c in a.citations:
        rev = f" Rev {c.version}" if c.version else ""
        print(f"  [{c.n}] {c.doc_no}{rev}, page {c.page}  ({c.source})")
    d = a.debug
    fallback = f"  (router chose {d.get('route')}, fell back: {d['fallback']})" if d.get("fallback") else ""
    print(f"\n-- route: {a.route}{fallback}")
    if d.get("sql"):
        print(f"-- SQL: {' '.join(str(d['sql']).split())}")
        for row in d.get("sql_rows", [])[:10]:
            print(f"   {' | '.join(row)}")
    if d.get("sql_detail"):
        print(f"-- SQL problem: {d['sql_detail']}")
    print(f"-- access: {d.get('access_level')}   ids: {d.get('ids') or '-'}   unknown ids: {d.get('unknown_ids') or '-'}"
          f"   candidates: {d.get('candidates', '-')}   top rerank score: {d.get('top_rerank_score', '-')}")
    for i, s in enumerate(d.get("sources", []), start=1):
        print(f"   {i}. {s['score']:7.2f}  {s['source']:<24} p{s['page']}  ({s['found_by']})")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # answers may contain —, ±, °
    args = parse_args()
    app = build_query_app()
    try:
        print_answer(app.pipeline.ask(args.question, args.access))
    finally:
        app.store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
