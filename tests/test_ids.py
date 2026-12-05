"""Code detection in questions, with the patterns from config/client.yaml."""

from pathlib import Path

import pytest

from org_intel.config.client_config import load_client_config
from org_intel.query.ids import find_ids

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = load_client_config(ROOT / "config" / "client.yaml").retrieval.id_patterns


@pytest.mark.parametrize(
    ("question", "codes"),
    [
        ("What is the tie-bolt torque for HX-4421?", ["HX-4421"]),
        ("Which machine, CNC-07 or CNC-11, had more porosity?", ["CNC-07", "CNC-11"]),
        ("What does SOP-QA-001 say about sampling?", ["SOP-QA-001"]),
        ("How hard must gasket gk-118 be?", ["GK-118"]),  # lower case still counts
        ("How often must torque wrenches be calibrated?", []),
        ("What happened in Q3 2026 and under ISO 9001?", []),  # no code-like tokens
        ("Is HX-4421 the same as HX-4421?", ["HX-4421"]),  # no duplicates
    ],
)
def test_find_ids(question: str, codes: list[str]) -> None:
    assert find_ids(question, PATTERNS) == codes


def test_look_alike_codes_stay_distinct() -> None:
    assert find_ids("Compare HX-4412 with HX-4421", PATTERNS) == ["HX-4412", "HX-4421"]
