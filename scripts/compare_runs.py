r"""Compare two evaluation runs and write eval/results/compare-<A>-vs-<B>.md.

    .venv\Scripts\python scripts\compare_runs.py eval\results\2026-12-06-router-off.json eval\results\2026-12-06-router-on.json

A is the "before" run, B the "after" run. Questions up to --regression-upto (default 40) are the frozen
regression set: any of them that got worse in B is listed as a regression.
"""

import argparse
import json
import sys
from pathlib import Path

from org_intel.evaluation.compare import compare_markdown


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("before", type=Path, help="run A (.json)")
    parser.add_argument("after", type=Path, help="run B (.json)")
    parser.add_argument("--regression-upto", type=int, default=40, help="last question number of the regression set")
    return parser.parse_args()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args()
    a, b = (json.loads(p.read_text(encoding="utf-8")) for p in (args.before, args.after))
    out = args.after.parent / f"compare-{args.before.stem}-vs-{args.after.stem}.md"
    out.write_text(compare_markdown(a, b, args.regression_upto), encoding="utf-8", newline="\n")
    print(out.read_text(encoding="utf-8"))
    print(f"Written: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
