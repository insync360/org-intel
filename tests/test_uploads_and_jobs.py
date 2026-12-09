"""M12.1: uploads of any size (streamed to disk, a free-disk reserve instead of a size cap), the server-side job list
that survives the page being closed, and the time estimate."""

import io
from pathlib import Path

import pytest

from org_intel.api.documents import MB, UploadRejected, save_upload
from org_intel.api.jobs import DONE, QUEUED, RUNNING, InMemoryJobStore, IngestTimer, Job, JobRunner, with_eta
from org_intel.config.client_config import UploadsConfig
from org_intel.ingestion.pipeline import INGESTED, SKIPPED, FileResult

RULES = UploadsConfig(max_mb=None, min_free_mb=100, jobs_kept=5)
PLENTY = lambda folder: 10_000 * MB  # noqa: E731 - a disk with room to spare


def big_pdf(mb: int) -> io.BytesIO:
    return io.BytesIO(b"%PDF-1.7\n" + b"x" * (mb * MB))


def test_a_large_file_is_saved_whole_with_no_size_limit(tmp_path: Path) -> None:
    path = save_upload("BIG-1.pdf", big_pdf(30), tmp_path, RULES, free=PLENTY)
    assert path == tmp_path / "BIG-1.pdf" and path.stat().st_size == 30 * MB + 9
    assert [p.name for p in tmp_path.iterdir()] == ["BIG-1.pdf"]  # the .part file was renamed


def test_a_set_limit_still_refuses_bigger_files_and_leaves_nothing(tmp_path: Path) -> None:
    rules = UploadsConfig(max_mb=2, jobs_kept=5)
    with pytest.raises(UploadRejected) as err:
        save_upload("BIG-1.pdf", big_pdf(3), tmp_path, rules, free=PLENTY)
    assert err.value.status == 413 and list(tmp_path.iterdir()) == []


def test_an_upload_that_would_fill_the_disk_is_refused_and_cleaned_up(tmp_path: Path) -> None:
    with pytest.raises(UploadRejected) as err:
        # 103 MB free before the upload, shrinking as the file is written; 100 MB must stay free
        save_upload("BIG-1.pdf", big_pdf(5), tmp_path, RULES,
                    free=lambda folder: 103 * MB - sum(f.stat().st_size for f in folder.iterdir()))
    assert err.value.status == 507 and "disk is nearly full" in str(err.value)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(("name", "content"), [("a.txt", b"%PDF-1"), ("../a.pdf", b"%PDF-1"), ("a.pdf", b"hello")])
def test_bad_names_and_non_pdfs_are_refused_before_anything_is_written(tmp_path: Path, name, content) -> None:
    with pytest.raises(UploadRejected) as err:
        save_upload(name, io.BytesIO(content), tmp_path, RULES, free=PLENTY)
    assert err.value.status == 400 and list(tmp_path.iterdir()) == []


# --- the time estimate ---------------------------------------------------------------------------------------------

def test_the_estimate_starts_from_config_and_learns_a_line() -> None:
    timer = IngestTimer(base=15, per_page=4, keep=20)
    assert timer.estimate(10) == 55
    for pages, seconds in [(1, 12), (10, 30), (50, 110)]:  # 10 s + 2 s per page
        timer.record(pages, seconds)
    base, per_page = timer.rates()
    assert per_page == pytest.approx(2, abs=0.01) and base == pytest.approx(10, abs=0.5)
    assert timer.estimate(100) == pytest.approx(210, abs=1)


def test_one_page_count_only_learns_the_base() -> None:
    timer = IngestTimer(base=15, per_page=4, keep=20)
    timer.record(1, 24)
    timer.record(1, 26)
    assert timer.rates() == (21, 4)


def test_eta_adds_up_the_jobs_ahead() -> None:
    now = 1000.0
    jobs = [Job("a", "A.pdf", status=DONE, estimate=50),
            Job("b", "B.pdf", status=RUNNING, estimate=60, started=now - 20),  # 40 s left
            Job("c", "C.pdf", status=QUEUED, estimate=30),
            Job("d", "D.pdf", status=RUNNING, estimate=10, started=now - 99)]  # late: shown as 5 s, never 0
    etas = {j.id: eta for j, eta in with_eta(jobs, now)}
    assert etas == {"a": None, "b": 40, "c": 70, "d": 75}


def test_an_unknown_estimate_makes_later_ones_unknown() -> None:
    jobs = [Job("reset", "Empty", status=QUEUED, kind="task"), Job("b", "B.pdf", estimate=30)]
    assert [eta for _, eta in with_eta(jobs, 0)] == [None, None]


def test_the_runner_lists_newest_first_and_times_real_ingests_only(tmp_path: Path) -> None:
    timer = IngestTimer(base=15, per_page=4, keep=20)
    results = {"A.pdf": INGESTED, "B.pdf": SKIPPED}
    runner = JobRunner(InMemoryJobStore(5), lambda p, s: FileResult(p.name, "sop", results[p.name], 1, "X"), timer)
    runner.submit(tmp_path / "A.pdf", pages=3)
    runner.submit(tmp_path / "B.pdf", pages=7)
    runner.wait()
    jobs = runner.list()
    assert [j["file"] for j in jobs] == ["B.pdf", "A.pdf"] and all(j["status"] == DONE for j in jobs)
    assert jobs[1]["pages"] == 3 and jobs[1]["estimate_seconds"] == 27 and jobs[1]["eta_seconds"] is None
    assert len(timer._seen) == 1  # the skipped copy (already stored) took no real time, so it is not learned from


# --- every document gets an access level the rules know (an empty one hid uploads from everybody) -----------------

@pytest.fixture
def client_config():
    from org_intel.config.client_config import load_client_config

    return load_client_config(Path(__file__).resolve().parents[1] / "config" / "client.yaml")


@pytest.mark.parametrize(("found", "level"), [
    ("", "internal"),               # your own PDF: no "Classification:" line -> the configured default
    ("Confidential", "confidential"),
    ("PUBLIC", "public"),
    ("Restricted", "confidential"),  # a word we don't know -> the highest level, never a lower one
])
def test_access_level_for(client_config, found: str, level: str) -> None:
    from org_intel.ingestion.metadata import access_level_for

    assert access_level_for(found, client_config) == level


def test_a_default_level_that_does_not_exist_is_refused(client_config) -> None:
    from org_intel.config.client_config import ClientConfig

    data = client_config.model_dump()
    data["ingestion"]["default_access_level"] = "secret"
    with pytest.raises(ValueError, match="ingestion.default_access_level"):
        ClientConfig.model_validate(data)


# --- one bad passage or page no longer fails a whole manual ---------------------------------------------------------

class RefusingEmbedder:
    """Refuses (HTTP 422, safety screening) any batch that holds a text with 'BAD' in it."""

    def __init__(self) -> None:
        self.calls = 0

    def embed_documents(self, texts):
        from org_intel.clients.http import ModelApiError

        self.calls += 1
        if any("BAD" in t for t in texts):
            raise ModelApiError('embeddings -> HTTP 422: {"error": {"message": "input rejected by content safety screening"}}', 422)
        return [[float(len(t))] for t in texts]


def test_refused_passages_are_left_out_and_the_rest_is_embedded() -> None:
    from org_intel.ingestion.pipeline import embed_around_refusals

    texts = ["a", "bb", "BAD one", "ccc", "dddd", "BAD two", "e", "ff"]
    found = embed_around_refusals(RefusingEmbedder(), texts)
    assert [v is None for v in found] == [False, False, True, False, False, True, False, False]
    assert found[3] == [3.0]  # vectors stay with their own text


def test_other_model_errors_still_fail() -> None:
    from org_intel.clients.http import ModelApiError
    from org_intel.ingestion.pipeline import embed_around_refusals

    class Down:
        def embed_documents(self, texts):
            raise ModelApiError("embeddings -> HTTP 401: unauthorized", 401)

    with pytest.raises(ModelApiError):
        embed_around_refusals(Down(), ["a", "b"])


def test_a_page_pypdf_cannot_read_is_left_out(tmp_path: Path, monkeypatch) -> None:
    from pypdf import PageObject
    from pypdf.errors import LimitReachedError
    from reportlab.pdfgen import canvas

    from org_intel.ingestion.extractors import PdfExtractor

    path = tmp_path / "MFG-008.pdf"
    c = canvas.Canvas(str(path))
    for n in (1, 2, 3):
        c.drawString(72, 720, f"page {n} text")
        c.showPage()
    c.save()
    real = PageObject.extract_text

    def flaky(self, *args, **kwargs):
        if "page 2" in real(self, *args, **kwargs):
            raise LimitReachedError("Reached maximum number of tokens per stream.")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(PageObject, "extract_text", flaky)
    doc = PdfExtractor().extract(path)
    assert doc.unreadable_pages == [2]
    assert [bool(p.text) for p in doc.pages] == [True, False, True]


# --- the upload list after a reset, and trying a failed upload again ------------------------------------------------

def test_forget_finished_uploads_keeps_running_ones_and_tasks(tmp_path: Path) -> None:
    store = InMemoryJobStore(10)
    for job in (Job("done", "A.pdf", status=DONE), Job("failed", "B.pdf", status="failed"),
                Job("running", "C.pdf", status=RUNNING), Job("reset", "Empty", status=DONE, kind="task")):
        store.add(job)
    runner = JobRunner(store, lambda p, s: None)
    assert runner.forget_finished_uploads() == 2
    assert sorted(j.id for j in store.all()) == ["reset", "running"]


# --- M12.1: the graph step reads any document ------------------------------------------------------------------------

def _doc(text: str):
    from org_intel.ingestion.models import Document, Page

    return Document("MFG-005.pdf", Path("MFG-005.pdf"), "h", [Page(1, text)], "Haas lathe manual")


def test_windows_spread_over_a_long_document() -> None:
    from org_intel.ingestion.graph_links import windows

    text = "".join(f"{i:05d}" for i in range(4000))  # 20,000 characters
    found = windows(_doc(text), max_chars=3000, window_chars=1000)
    assert len(found) == 3 and all(len(w) == 1000 for w in found)
    assert found[0].startswith("00000") and found[-1].endswith("03999")  # start and end of the document
    assert windows(_doc("short text"), 3000, 1000) == ["short text"]


def test_graph_links_are_checked_and_merged() -> None:
    from org_intel.config.client_config import GraphExtractionConfig
    from org_intel.ingestion.graph_links import GraphLinkExtractor

    reply = ('{"links": ['
             '{"from": "ST-20", "from_type": "machine", "relation": "Uses", "to": "TSC pump", "to_type": "component"},'
             '{"from": "st-20", "from_type": "machine", "relation": "uses", "to": "tsc pump", "to_type": "component"},'
             '{"from": "ST-20", "from_type": "spaceship", "relation": "uses", "to": "X1", "to_type": "part"},'
             '{"from": "ST-20", "from_type": "machine", "relation": "is very often connected with", "to": "X", "to_type": "part"}]}')

    class Llm:
        calls = 0

        def chat(self, messages, **options):
            Llm.calls += 1
            if Llm.calls == 2:
                raise RuntimeError("HTTP 422: safety screening")
            return reply

    cfg = GraphExtractionConfig(enabled=True, max_chars=20, window_chars=10)
    links, skipped = GraphLinkExtractor(Llm(), cfg).extract(_doc("a" * 30))
    assert skipped == 1
    assert links == [{"from_name": "ST-20", "from_type": "machine", "relation": "uses", "to_name": "TSC pump",
                      "to_type": "component"}]


@pytest.mark.parametrize("name, ok", [("Haas ST-20", True), ("4140 steel", True), ("ISO 9001", True), ("M16 tie-bolts", True),
                                      ("12 months", False), ("28 Nm", False), ("Design pressure 10 bar", False),
                                      ("Step 5", False), ("cracks", False), ("2026-03-01", False)])
def test_only_named_things_become_graph_entities(name: str, ok: bool) -> None:
    from org_intel.ingestion.graph_links import good_name

    assert good_name(name) is ok
