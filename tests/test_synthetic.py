"""The synthetic dataset is re-runnable, consistent with the fact sheet, and the golden set is checkable."""

import fnmatch
import hashlib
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
    assert 18 <= len(pdfs) <= 25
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
    assert 35 <= len(questions) <= 45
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
