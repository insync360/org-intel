"""Generate the synthetic Quality-department PDFs and the golden question set.

    ./dev.ps1 samples
    .venv\\Scripts\\python scripts\\generate_samples.py --out data/samples --golden eval/golden.yaml

Re-runnable: the same facts always produce byte-identical PDFs.
"""

import argparse
from collections import Counter
from pathlib import Path

from org_intel.synthetic import generate
from org_intel.synthetic.golden import golden_set


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path("data/samples"))
    parser.add_argument("--golden", type=Path, default=Path("eval/golden.yaml"))
    args = parser.parse_args()

    specs = generate(args.out, args.golden)

    print(f"Wrote {len(specs)} PDFs + manifest.yaml to {args.out}")
    for doc_type, n in sorted(Counter(s.doc_type for s in specs).items()):
        print(f"  {doc_type:<10} {n}")

    questions = golden_set()
    unanswerable = sum(not q["answerable"] for q in questions)
    print(f"\nWrote {len(questions)} questions to {args.golden} "
          f"({unanswerable} unanswerable = {unanswerable / len(questions):.0%})")
    for ftype, n in Counter(q["failure_type"] for q in questions).items():
        print(f"  {ftype:<15} {n}")


if __name__ == "__main__":
    main()
