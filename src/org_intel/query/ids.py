"""Find part, machine and document codes in a question (HX-4421, CNC-07, SOP-QA-001).

Vector search is weakest exactly here: HX-4421 and HX-4412 "mean" almost the same thing to an
embedding model. So codes get their own exact-match path, and a code that exists in no document
lets us say "not found" with confidence.
"""

import re


def find_ids(question: str, patterns: list[str]) -> list[str]:
    """All codes matching any pattern, in order of appearance, without duplicates."""
    found: list[tuple[int, str]] = []
    for pattern in patterns:
        found += [(m.start(), m.group(0)) for m in re.finditer(pattern, question.upper())]
    ordered = [code for _, code in sorted(found)]
    return list(dict.fromkeys(ordered))
