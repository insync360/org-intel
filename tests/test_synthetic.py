"""The synthetic dataset is re-runnable, consistent with the fact sheet, and the golden set is checkable."""

import fnmatch
import hashlib
import json
import re
from pathlib import Path

import pytest
import yaml
from pypdf import PdfReader

from org_intel.config.client_config import load_client_config
from org_intel.synthetic import generate
from org_intel.synthetic.golden import FAILURE_TYPES

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def generated(tmp_path_factory) -> tuple[Path, list[dict], list[dict]]:
    base = tmp_path_factory.mktemp("gen")
    out, golden = base / "samples", base / "golden.yaml"
    generate(out, golden)
    manifest = yaml.safe_load((out / "manifest.yaml").read_text(encoding="utf-8"))["documents"]
    questions = yaml.safe_load(golden.read_text(encoding="utf-8"))["questions"]
    return out, manifest, questions


@pytest.fixture(scope="module")
def texts(generated) -> dict[str, str]:
    out, manifest, _ = generated
    return {d["file"]: _pdf_text(out / d["file"]) for d in manifest}


def _pdf_text(path: Path) -> str:
    raw = " ".join(page.extract_text() or "" for page in PdfReader(path).pages)
    return re.sub(r"\s+", " ", raw).lower()


def _hashes(folder: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir())}


def test_writes_pdfs_and_manifest(generated) -> None:
    out, manifest, _ = generated
    pdfs = sorted(p.name for p in out.glob("*.pdf"))
    assert 30 <= len(pdfs) <= 36  # M6: 11 monthly QC reports, 8 contracts
    assert pdfs == sorted(d["file"] for d in manifest)


def test_filenames_match_client_doc_types(generated) -> None:
    _, manifest, _ = generated
    doc_types = load_client_config(ROOT / "config" / "client.yaml").doc_types
    for d in manifest:
        if d["doc_type"] == "default":
            continue
        assert fnmatch.fnmatch(d["file"], doc_types[d["doc_type"]].match), d["file"]


def test_exactly_one_latest_per_doc_no(generated) -> None:
    _, manifest, _ = generated
    for doc_no in {d["doc_no"] for d in manifest}:
        assert sum(d["is_latest"] for d in manifest if d["doc_no"] == doc_no) == 1, doc_no


def test_rerun_is_byte_identical(generated, tmp_path) -> None:
    out, _, _ = generated
    generate(tmp_path / "samples", tmp_path / "golden.yaml")
    assert _hashes(out) == _hashes(tmp_path / "samples")


def test_committed_golden_matches_generator(generated) -> None:
    out, _, _ = generated
    committed = ROOT / "eval" / "golden.yaml"
    regenerated = out.parent / "golden.yaml"
    assert committed.read_text(encoding="utf-8") == regenerated.read_text(encoding="utf-8"), \
        "eval/golden.yaml is stale: run ./dev.ps1 samples"


def test_golden_shape(generated) -> None:
    _, _, questions = generated
    assert 45 <= len(questions) <= 60  # M8: 47 + 7 follow-ups
    assert len({q["id"] for q in questions}) == len(questions)
    assert {q["failure_type"] for q in questions} == set(FAILURE_TYPES)
    share = sum(not q["answerable"] for q in questions) / len(questions)
    assert 0.10 <= share <= 0.15


def test_source_docs_exist(generated) -> None:
    _, manifest, questions = generated
    files = {d["file"] for d in manifest}
    for q in questions:
        assert set(q["source_docs"]) <= files, q["id"]
        assert bool(q["source_docs"]) == q["answerable"], q["id"]


def test_must_contain_facts_are_in_the_source_text(generated, texts) -> None:
    _, _, questions = generated
    for q in questions:
        if q["failure_type"] == "visual":
            continue
        source_text = " ".join(texts[f] for f in q["source_docs"])
        for fact in q["must_contain"]:
            if q.get("aggregate") and fact.isdigit():
                continue  # a computed total (e.g. 210 = sum of 6 reports) is in no single document
            assert fact.lower() in source_text, f"{q['id']}: '{fact}' not in {q['source_docs']}"


def test_visual_facts_are_only_in_images(generated, texts) -> None:
    _, _, questions = generated
    visual = [q for q in questions if q["failure_type"] == "visual"]
    assert visual
    all_text = " ".join(texts.values())
    for q in visual:
        for fact in q["must_contain"]:
            assert fact.lower() not in all_text, f"{q['id']}: '{fact}' is extractable text"


def test_unanswerable_terms_appear_nowhere(generated, texts) -> None:
    _, _, questions = generated
    all_text = " ".join(texts.values())
    for q in questions:
        for term in q.get("absent_terms", []):
            assert term.lower() not in all_text, f"{q['id']}: '{term}' found in documents"


# Fingerprint of Q01-Q40 as committed at the end of M5. They are the regression set: never change them.
Q01_Q40_SHA256 = "98f7b4e1b1d8e16bcd7119fdb5ddc9614b909f43ddf05aab4329b6b1c5f76a31"


def test_q01_to_q40_are_frozen(generated) -> None:
    _, _, questions = generated
    first_40 = json.dumps(questions[:40], sort_keys=True, ensure_ascii=False).encode()
    assert hashlib.sha256(first_40).hexdigest() == Q01_Q40_SHA256, "Q01-Q40 changed: they are the regression set"


def test_aggregate_questions_need_more_documents_than_top_n(generated) -> None:
    _, _, questions = generated
    top_n = load_client_config(ROOT / "config" / "client.yaml").retrieval.top_n
    aggregate = [q for q in questions if q.get("aggregate")]
    assert aggregate and all(int(q["id"][1:]) > 40 for q in aggregate)
    for q in aggregate:
        assert len(q["source_docs"]) > top_n, f"{q['id']}: only {len(q['source_docs'])} source docs"


def test_follow_ups_carry_their_earlier_turn(generated) -> None:
    """M8: Q48+ only make sense with their history; every earlier question is itself a full question."""
    _, _, questions = generated
    follow_ups = [q for q in questions if q["failure_type"] == "follow_up"]
    assert len(follow_ups) >= 6
    assert all(int(q["id"][1:]) >= 48 for q in follow_ups)
    assert any(not q["answerable"] for q in follow_ups)  # one must still decline after the rewrite
    for q in follow_ups:
        assert q["history"] and q["read_as"], q["id"]
        for turn in q["history"]:
            assert turn["question"].endswith("?") and turn["answer"], q["id"]
    assert all("history" not in q for q in questions if q["failure_type"] != "follow_up")
