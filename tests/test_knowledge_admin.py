"""M12: an admin empties the knowledge base or restores the samples (a staged job), or deletes one document.
Uploaded files are moved to data/removed, never deleted; nobody but an admin can do any of it."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from conftest import PASSWORD
from org_intel.api import knowledge
from org_intel.api.app import app
from org_intel.api.jobs import InMemoryJobStore, JobRunner
from org_intel.config.settings import Settings, get_settings


class FakeOps:
    def __init__(self) -> None:
        self.stored = {"SOP-1.pdf": "SOP-1", "UP-1.pdf": "UP-1"}
        self.calls: list[str] = []
        self.unlabelled: set[str] = set()
        self.unlinked: set[str] = set()
        self.outdated: set[str] = set()  # stored, but read the old way (M12.2)

    def clear(self) -> None:
        self.calls.append("clear")
        self.stored.clear()

    def ingest_folder(self, folder: Path) -> dict[str, int]:
        self.calls.append(f"ingest {folder.name}")
        self.stored["SOP-1.pdf"] = "SOP-1"
        return {"documents": 1, "passages": 4}

    def doc_no_of(self, source: str) -> str | None:
        return self.stored.get(source)

    def is_current(self, path: Path) -> bool:
        return path.name in self.stored and path.name not in self.outdated

    def remove(self, source: str, doc_no: str) -> str | None:
        self.calls.append(f"remove {source}")
        del self.stored[source]
        return None

    def ingest_file(self, path: Path) -> None:
        self.calls.append(f"ingest {path.name}")
        self.stored[path.name] = path.stem
        self.unlabelled.discard(path.name)

    def sources_without_level(self) -> list[str]:
        return sorted(self.unlabelled)

    def sources_without_links(self) -> list[str]:
        return sorted(self.unlinked)

    def fill_links(self, path: Path) -> int:
        self.unlinked.discard(path.name)
        return 7


@pytest.fixture
def setup(tmp_path: Path) -> Iterator[tuple[FakeOps, Settings, JobRunner]]:
    settings = Settings(_env_file=None, postgres_app_password="x", neo4j_password="x", api_key=SecretStr("k"),
                        upload_dir=tmp_path / "uploads", removed_dir=tmp_path / "removed",
                        documents_dir=tmp_path / "samples")
    settings.upload_dir.mkdir()
    (settings.upload_dir / "UP-1.pdf").write_bytes(b"%PDF-1.4 mine")
    ops, runner = FakeOps(), JobRunner(InMemoryJobStore(5), lambda path, on_stage: None)
    app.dependency_overrides[knowledge.get_knowledge_ops] = lambda: ops
    app.dependency_overrides[knowledge.get_runner] = lambda: runner
    app.dependency_overrides[get_settings] = lambda: settings
    yield ops, settings, runner
    for dep in (knowledge.get_knowledge_ops, knowledge.get_runner, get_settings):
        app.dependency_overrides.pop(dep, None)


def person(name: str) -> TestClient:
    c = TestClient(app)
    assert c.post("/auth/login", json={"username": name, "password": PASSWORD}).status_code == 200
    return c


def test_reset_to_empty_moves_uploads_and_keeps_them(setup) -> None:
    ops, settings, runner = setup
    r = person("boss").post("/admin/reset", json={"mode": "empty", "confirm": "RESET"})
    assert r.status_code == 202
    assert [s["stage"] for s in r.json()["stages"]] == ["clear", "files", "samples"]
    runner.wait()
    job = runner.get(r.json()["job_id"]).to_dict()
    assert job["status"] == "done"
    assert [s["status"] for s in job["stages"]] == ["done", "done", "skipped"]
    assert ops.calls == ["clear"] and ops.stored == {}
    assert not (settings.upload_dir / "UP-1.pdf").exists()
    kept = list(settings.removed_dir.glob("*/UP-1.pdf"))
    assert len(kept) == 1 and kept[0].read_bytes() == b"%PDF-1.4 mine"  # moved, not deleted
    assert job["result"]["moved_files"] == 1


def test_reset_to_samples_ingests_them_again(setup) -> None:
    ops, _, runner = setup
    r = person("boss").post("/admin/reset", json={"mode": "samples", "confirm": "RESET"})
    runner.wait()
    job = runner.get(r.json()["job_id"]).to_dict()
    assert ops.calls == ["clear", "ingest samples"] and job["result"]["documents"] == 1
    assert job["stages"][2] == {"stage": "samples", "status": "done", "detail": "1 sample documents, 4 passages"}


def test_reset_needs_the_word_and_an_admin(setup) -> None:
    ops, _, _ = setup
    assert person("boss").post("/admin/reset", json={"mode": "empty", "confirm": "reset"}).status_code == 422
    assert person("quality").post("/admin/reset", json={"mode": "empty", "confirm": "RESET"}).status_code == 403
    assert TestClient(app).post("/admin/reset", json={"mode": "empty", "confirm": "RESET"}).status_code == 401
    assert ops.calls == []


def test_a_failing_step_fails_the_job_with_its_message(setup) -> None:
    ops, _, runner = setup

    def broken() -> None:
        raise RuntimeError("Milvus is down")

    ops.clear = broken
    r = person("boss").post("/admin/reset", json={"mode": "empty", "confirm": "RESET"})
    runner.wait()
    job = runner.get(r.json()["job_id"]).to_dict()
    assert job["status"] == "failed" and "Milvus is down" in job["error"]


def test_delete_one_uploaded_document_moves_its_file(setup) -> None:
    ops, settings, _ = setup
    r = person("boss").delete("/documents/UP-1.pdf")
    assert r.status_code == 200 and r.json()["doc_no"] == "UP-1"
    assert ops.calls == ["remove UP-1.pdf"]
    assert not (settings.upload_dir / "UP-1.pdf").exists() and list(settings.removed_dir.glob("*/UP-1.pdf"))


def test_delete_checks_admin_name_and_existence(setup) -> None:
    ops, _, _ = setup
    assert person("quality").delete("/documents/SOP-1.pdf").status_code == 403
    assert person("boss").delete("/documents/NOPE.pdf").status_code == 404
    assert person("boss").delete("/documents/..").status_code in (404, 422)
    assert ops.calls == []


# --- M12.1: documents stored without an access level are read again when the API starts ---------------------------

def test_relabel_reads_hidden_documents_again(setup) -> None:
    ops, settings, runner = setup
    ops.unlabelled = {"UP-1.pdf", "GONE.pdf"}  # GONE.pdf has no file left to read
    knowledge.queue_relabel(ops, settings, runner)
    runner.wait()
    job = runner.list(kind="task")[0]
    assert job["status"] == "done" and job["file"] == knowledge.RELABEL_NAME
    assert ops.calls == ["remove UP-1.pdf", "ingest UP-1.pdf"]
    assert job["result"] == {"fixed": ["UP-1.pdf"], "missing": ["GONE.pdf"], "requeued": []}
    assert "file not found for GONE.pdf" in job["stages"][0]["detail"]


def test_relabel_with_nothing_to_fix_touches_nothing(setup) -> None:
    ops, settings, runner = setup
    knowledge.queue_relabel(ops, settings, runner)
    runner.wait()
    assert ops.calls == [] and runner.list(kind="task")[0]["stages"][0]["detail"] == "nothing to fix"


def test_emptying_clears_the_finished_uploads_from_the_list(setup) -> None:
    from org_intel.api.jobs import DONE, Job

    ops, _, runner = setup
    runner._store.add(Job("old", "MFG-005.pdf", status=DONE))
    person("boss").post("/admin/reset", json={"mode": "empty", "confirm": "RESET"})
    runner.wait()
    assert [j["file"] for j in runner.list()] == ["Empty the knowledge base"]


def test_uploads_that_never_finished_are_queued_again_at_startup(setup) -> None:
    ops, settings, runner = setup
    (settings.upload_dir / "MFG-008.pdf").write_bytes(b"%PDF-1.4 failed before")  # not in the knowledge base
    (settings.upload_dir / ".MFG-009.pdf.part").write_bytes(b"%PDF half sent")       # an unfinished upload: ignored
    knowledge.queue_relabel(ops, settings, runner)
    runner.wait()
    runner.wait()  # the requeued upload runs after the startup task
    uploads = runner.list(kind="upload")
    assert [j["file"] for j in uploads] == ["MFG-008.pdf"]  # UP-1.pdf is stored, so it is left alone
    assert runner.list(kind="task")[0]["result"]["requeued"] == ["MFG-008.pdf"]


def test_documents_stored_before_the_graph_step_get_their_links_at_startup(setup) -> None:
    ops, settings, runner = setup
    (settings.upload_dir / "MFG-005.pdf").write_bytes(b"%PDF-1.4")
    ops.unlinked = {"UP-1.pdf", "MFG-005.pdf", "GONE.pdf"}
    knowledge.queue_relabel(ops, settings, runner)
    for _ in range(4):
        runner.wait()
    graph = [j for j in runner.list(kind="task") if j["file"] == knowledge.GRAPH_NAME]
    assert graph and graph[0]["result"] == {"documents": 2, "links": 14, "missing": ["GONE.pdf"]}
    assert ops.unlinked == {"GONE.pdf"}


def test_uploads_read_the_old_way_are_read_again_at_startup(setup) -> None:
    """M12.2: a new ingestion.reading_version (layout tables, section passages) reaches the server's uploads."""
    ops, settings, runner = setup
    (settings.upload_dir / "UP-1.pdf").write_bytes(b"%PDF-1.4 stored before")
    ops.outdated.add("UP-1.pdf")
    knowledge.queue_relabel(ops, settings, runner)
    runner.wait()
    runner.wait()
    assert [j["file"] for j in runner.list(kind="upload")] == ["UP-1.pdf"]
    assert runner.list(kind="task")[0]["result"]["requeued"] == ["UP-1.pdf"]
