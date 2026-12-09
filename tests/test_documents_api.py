"""M8 documents API with fakes: register, upload checks, background jobs, serving the PDF (no databases)."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from org_intel.api.app import app, get_config, get_document_store, get_job_runner
from org_intel.api.documents import UploadRejected, check_upload, find_file
from org_intel.api.jobs import DONE, FAILED, InMemoryJobStore, Job, JobRunner
from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.config.settings import Settings, get_settings
from org_intel.ingestion.pipeline import EMPTY, INGESTED, STAGES, FileResult

ROOT = Path(__file__).resolve().parents[1]
KEY = "test-key-123"
H = {"X-API-Key": KEY}
PDF = b"%PDF-1.4\n% a tiny test file\n"

DOCS = [
    {"source": "SOP-QA-001_Rev1.pdf", "doc_no": "SOP-QA-001", "title": "Torque", "department": "quality",
     "doc_type": "sop", "version": "1", "date": "2024-01-01", "is_latest": False, "access_level": "internal"},
    {"source": "SOP-QA-001_Rev2.pdf", "doc_no": "SOP-QA-001", "title": "Torque", "department": "quality",
     "doc_type": "sop", "version": "2", "date": "2026-01-01", "is_latest": True, "access_level": "internal"},
    {"source": "CTR-2026-009.pdf", "doc_no": "CTR-2026-009", "title": "Supply", "department": "procurement",
     "doc_type": "contract", "version": "1", "date": "2026-02-01", "is_latest": True, "access_level": "confidential"},
]


class FakeDocStore:
    """Mimics row-level security: a row is visible only if its access level is in the caller's levels."""

    def list_documents(self, access_levels, department=None, doc_type=None, latest=None):
        return [d for d in DOCS if d["access_level"] in access_levels
                and (department is None or d["department"] == department)
                and (doc_type is None or d["doc_type"] == doc_type)
                and (latest is None or d["is_latest"] == latest)]

    def fact_totals(self, access_levels):
        return {"defects": {"rows": 55, "documents": 11},
                "contracts": {"rows": 8 if "confidential" in access_levels else 0,
                              "documents": 8 if "confidential" in access_levels else 0}}

    def document_visible(self, source, access_levels):
        return any(d["source"] == source and d["access_level"] in access_levels for d in DOCS)

    def document_summaries(self, access_levels, limit):
        return [d | {"summary": f"About {d['doc_no']}."} for d in DOCS if d["is_latest"] and d["access_level"] in access_levels][:limit]


@pytest.fixture
def config() -> ClientConfig:
    return load_client_config(ROOT / "config" / "client.yaml")


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    samples, uploads = tmp_path / "samples", tmp_path / "uploads"
    samples.mkdir()
    for d in DOCS:
        (samples / d["source"]).write_bytes(PDF)
    (tmp_path / "secret.pdf").write_bytes(PDF)  # outside both folders: must never be served
    return samples, uploads


def _fake_ingest(path: Path, on_stage) -> FileResult:
    for stage in STAGES:
        on_stage(stage, "running", "")
        on_stage(stage, "done", f"{stage} ok")
    return FileResult(path.name, "sop", INGESTED, 3, "SOP-QA-099", 0, (), True)


@pytest.fixture
def runner(config: ClientConfig) -> JobRunner:
    return JobRunner(InMemoryJobStore(config.uploads.jobs_kept), _fake_ingest)


@pytest.fixture
def client(config, folders, runner) -> Iterator[TestClient]:
    samples, uploads = folders
    settings = Settings(_env_file=None, postgres_app_password="x", neo4j_password="x", api_key=SecretStr(KEY),
                        documents_dir=samples, upload_dir=uploads)
    app.dependency_overrides.update({get_settings: lambda: settings, get_config: lambda: config,
                                     get_document_store: FakeDocStore, get_job_runner: lambda: runner})
    yield TestClient(app)
    app.dependency_overrides.clear()


# --- GET /documents -------------------------------------------------------------------------------

def test_register_hides_documents_above_the_callers_level(client: TestClient) -> None:
    internal = client.get("/documents", params={"access_level": "internal"}, headers=H).json()
    assert [d["source"] for d in internal["documents"]] == ["SOP-QA-001_Rev1.pdf", "SOP-QA-001_Rev2.pdf"]
    confidential = client.get("/documents", params={"access_level": "confidential"}, headers=H).json()
    assert "CTR-2026-009.pdf" in [d["source"] for d in confidential["documents"]]


def test_register_flags_superseded_and_counts_latest(client: TestClient) -> None:
    body = client.get("/documents", params={"access_level": "confidential"}, headers=H).json()
    status = {d["source"]: d["status"] for d in body["documents"]}
    assert status["SOP-QA-001_Rev1.pdf"] == "superseded" and status["SOP-QA-001_Rev2.pdf"] == "latest"
    totals = body["totals"]
    assert totals["documents"] == 2 and totals["by_type"] == {"sop": 1, "contract": 1}
    assert totals["facts"]["defects"] == {"rows": 55, "documents": 11}


def test_register_filters(client: TestClient) -> None:
    body = client.get("/documents", params={"access_level": "confidential", "doc_type": "sop", "latest": "true"},
                      headers=H).json()
    assert [d["source"] for d in body["documents"]] == ["SOP-QA-001_Rev2.pdf"]
    body = client.get("/documents", params={"access_level": "confidential", "department": "procurement"},
                      headers=H).json()
    assert [d["doc_no"] for d in body["documents"]] == ["CTR-2026-009"]


def test_register_unknown_level_is_422(client: TestClient) -> None:
    assert client.get("/documents", params={"access_level": "top-secret"}, headers=H).status_code == 422


# --- GET /documents/{source}/file -----------------------------------------------------------------

def test_file_is_served_inline(client: TestClient) -> None:
    r = client.get("/documents/SOP-QA-001_Rev2.pdf/file", headers=H)
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-type"] == "application/pdf" and r.headers["content-disposition"].startswith("inline")


def test_file_above_the_callers_level_is_404(client: TestClient) -> None:
    assert client.get("/documents/CTR-2026-009.pdf/file", params={"access_level": "internal"}, headers=H).status_code == 404
    assert client.get("/documents/CTR-2026-009.pdf/file", params={"access_level": "confidential"},
                      headers=H).status_code == 200


@pytest.mark.parametrize("name", ["..%2Fsecret.pdf", "..%5Csecret.pdf", "secret.pdf", "missing.pdf", "..", "a b.pdf"])
def test_file_never_leaves_the_two_folders(client: TestClient, name: str) -> None:
    assert client.get(f"/documents/{name}/file", headers=H).status_code == 404


def test_find_file_matches_exact_names_only(folders) -> None:
    samples, uploads = folders
    assert find_file("SOP-QA-001_Rev2.pdf", [uploads, samples]) == (samples / "SOP-QA-001_Rev2.pdf").resolve()
    assert find_file("../secret.pdf", [samples]) is None
    assert find_file("sop-qa-001_rev2.pdf", [samples]) is None  # exact name, even on Windows


def test_upload_folder_wins_over_samples(folders) -> None:
    samples, uploads = folders
    uploads.mkdir()
    (uploads / "SOP-QA-001_Rev2.pdf").write_bytes(b"%PDF newer")
    assert find_file("SOP-QA-001_Rev2.pdf", [uploads, samples]).parent == uploads.resolve()


# --- POST /documents + GET /jobs/{id} ------------------------------------------------------------

def test_upload_runs_a_job_with_seven_stages(client: TestClient, runner: JobRunner, folders) -> None:
    r = client.post("/documents", files={"file": ("SOP-QA-099.pdf", PDF, "application/pdf")}, headers=H)
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    assert (folders[1] / "SOP-QA-099.pdf").read_bytes() == PDF

    runner.wait()
    job = client.get(f"/jobs/{job_id}", headers=H).json()
    assert job["status"] == DONE and [s["stage"] for s in job["stages"]] == list(STAGES)
    assert all(s["status"] == "done" for s in job["stages"]) and job["stages"][1]["detail"] == "classify ok"
    assert job["result"]["doc_no"] == "SOP-QA-099" and job["result"]["passages"] == 3


@pytest.mark.parametrize(("name", "content", "status"), [
    ("notes.txt", b"%PDF-1.4", 400),            # wrong extension
    ("fake.pdf", b"hello", 400),                # not a PDF inside
    ("../evil.pdf", PDF, 400),                  # a folder in the name
    ("my file.pdf", PDF, 400),                  # a space
])
def test_upload_refuses_bad_files(client: TestClient, name: str, content: bytes, status: int, folders) -> None:
    r = client.post("/documents", files={"file": (name, content, "application/pdf")}, headers=H)
    assert r.status_code == status
    assert not folders[1].exists() or list(folders[1].iterdir()) == []  # nothing saved


def test_upload_too_big_is_413(config: ClientConfig) -> None:
    config.uploads.max_mb = 0.001
    with pytest.raises(UploadRejected) as err:
        check_upload("big.pdf", b"%PDF" + b"x" * 2000, config.uploads)
    assert err.value.status == 413


def test_unknown_job_is_404(client: TestClient) -> None:
    assert client.get("/jobs/nope", headers=H).status_code == 404


def test_upload_needs_the_key(client: TestClient) -> None:
    assert client.post("/documents", files={"file": ("a.pdf", PDF, "application/pdf")}).status_code == 401


# --- the job runner on its own ----------------------------------------------------------------------

def test_failed_ingest_marks_the_job_failed(tmp_path: Path) -> None:
    def broken(path, on_stage):
        on_stage("extract", "running", "")
        on_stage("extract", "failed", "RuntimeError: bad pdf")
        raise RuntimeError("bad pdf")

    runner = JobRunner(InMemoryJobStore(5), broken)
    job = runner.submit(tmp_path / "x.pdf")
    runner.wait()
    done = runner.get(job.id)
    assert done.status == FAILED and done.error == "RuntimeError: bad pdf" and done.stages["extract"]["status"] == "failed"


def test_empty_pdf_job_is_failed_with_plain_words(tmp_path: Path) -> None:
    runner = JobRunner(InMemoryJobStore(5), lambda p, s: FileResult(p.name, "sop", EMPTY))
    job = runner.submit(tmp_path / "scan.pdf")
    runner.wait()
    assert runner.get(job.id).status == FAILED and "no text found" in runner.get(job.id).error


def test_job_store_forgets_the_oldest_finished_jobs() -> None:
    store = InMemoryJobStore(keep=2)
    for i in range(4):
        store.add(Job(f"j{i}", "a.pdf", status=DONE))
    store.add(Job("running", "b.pdf"))
    assert store.get("j0") is None and store.get("j1") is None and store.get("j3") is not None
    assert store.get("running") is not None


# --- M12.1: any size, and the job list the page reads when it opens again ------------------------------------------

def test_a_file_over_the_old_20_mb_limit_is_accepted(client: TestClient, runner: JobRunner, folders) -> None:
    big = PDF + b"x" * (25 * 1024 * 1024)
    r = client.post("/documents", files={"file": ("SOP-QA-099.pdf", big, "application/pdf")}, headers=H)
    assert r.status_code == 202 and r.json()["estimate_seconds"] > 0
    assert (folders[1] / "SOP-QA-099.pdf").stat().st_size == len(big)


def test_jobs_lists_every_upload_newest_first(client: TestClient, runner: JobRunner) -> None:
    for name in ("SOP-QA-097.pdf", "SOP-QA-098.pdf"):
        client.post("/documents", files={"file": (name, PDF, "application/pdf")}, headers=H)
    runner.wait()
    jobs = client.get("/jobs", params={"kind": "upload"}, headers=H).json()["jobs"]
    assert [j["file"] for j in jobs] == ["SOP-QA-098.pdf", "SOP-QA-097.pdf"]
    assert all(j["status"] == DONE and j["kind"] == "upload" for j in jobs)
    assert client.get("/jobs", params={"kind": "nonsense"}, headers=H).status_code == 422


def test_a_failed_upload_can_be_tried_again_from_the_file_on_the_server(client: TestClient, folders) -> None:
    from org_intel.api.jobs import FAILED as F
    calls = []

    def flaky(path, on_stage):
        calls.append(path.name)
        if len(calls) == 1:
            raise RuntimeError("HTTP 422: rejected")
        return _fake_ingest(path, on_stage)

    runner = JobRunner(InMemoryJobStore(5), flaky)
    app.dependency_overrides[get_job_runner] = lambda: runner
    first = client.post("/documents", files={"file": ("SOP-QA-096.pdf", PDF, "application/pdf")}, headers=H).json()
    runner.wait()
    assert client.get(f"/jobs/{first['job_id']}", headers=H).json()["status"] == F
    again = client.post(f"/jobs/{first['job_id']}/retry", headers=H)
    assert again.status_code == 202
    runner.wait()
    jobs = client.get("/jobs", headers=H).json()["jobs"]
    assert [(j["file"], j["status"]) for j in jobs] == [("SOP-QA-096.pdf", DONE)]  # the failed one was replaced
    assert calls == ["SOP-QA-096.pdf", "SOP-QA-096.pdf"]
    assert client.post(f"/jobs/{again.json()['job_id']}/retry", headers=H).status_code == 409  # only failed ones



# --- M12.1: GET /app/intro --------------------------------------------------------------------------

class EchoLlm:
    def __init__(self, reply="") -> None:
        self.prompts, self.reply = [], reply

    def chat(self, messages, **options):
        self.prompts.append(messages[0].content)
        return self.reply


def test_intro_is_written_from_the_documents_the_caller_may_see(client: TestClient) -> None:
    from org_intel.api.app import get_intro_writer
    from org_intel.query.conversation import IntroWriter

    llm = EchoLlm('{"site": "Plant 2 quality documents", "about": "Ask about SOPs.", '
                  '"questions": ["What does SOP-QA-001 Rev 2 change?", "not a question"]}')
    writer = IntroWriter(llm, 5, 100, 50)  # one instance, as the app's lru_cache keeps it
    app.dependency_overrides[get_intro_writer] = lambda: writer
    internal = client.get("/app/intro", params={"access_level": "internal"}, headers=H).json()
    assert internal == {"site": "Plant 2 quality documents", "about": "Ask about SOPs.",
                        "questions": ["What does SOP-QA-001 Rev 2 change?"], "documents": 1}
    assert "CTR-2026-009" not in llm.prompts[0]  # a document above the level never reaches the prompt
    client.get("/app/intro", params={"access_level": "internal"}, headers=H)
    assert len(llm.prompts) == 1  # the same documents: answered from memory
    client.get("/app/intro", params={"access_level": "confidential"}, headers=H)
    assert "CTR-2026-009" in llm.prompts[1]


def test_intro_falls_back_to_plain_questions_and_to_config_when_off(client: TestClient, config) -> None:
    from org_intel.api.app import get_intro_writer
    from org_intel.query.conversation import IntroWriter

    class Down:
        def chat(self, messages, **options):
            raise RuntimeError("model down")

    app.dependency_overrides[get_intro_writer] = lambda: IntroWriter(Down(), 5, 100, 50)
    down = client.get("/app/intro", params={"access_level": "internal"}, headers=H).json()
    assert down["questions"] == ["What does SOP-QA-001 cover?"] and down["site"] == ""
    app.dependency_overrides[get_intro_writer] = lambda: None
    off = client.get("/app/intro", headers=H).json()
    assert off["site"] == config.ui.site and off["questions"] == [q.text for q in config.ui.example_questions]


def test_an_empty_knowledge_base_has_no_starter_questions() -> None:
    from org_intel.query.conversation import IntroWriter

    llm = EchoLlm()
    assert IntroWriter(llm, 5, 100, 50).write([]).to_dict() == {"site": "", "about": "", "questions": [], "documents": 0}
    assert llm.prompts == []
