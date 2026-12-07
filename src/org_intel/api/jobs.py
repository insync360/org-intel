"""Background upload jobs (M8): POST /documents queues one, GET /jobs/{id} shows its 7 stages live.

One worker thread runs one ingest at a time: simple, and it keeps us under the NVIDIA free tier's
~40 requests/minute. Jobs live in memory (`InMemoryJobStore`), so an API restart forgets them; the documents
themselves are already stored. A database-backed `JobStore` can replace it later without touching the routes.
"""

import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from org_intel.ingestion.pipeline import EMPTY, STAGES, WAITING, FileResult, StageCallback

QUEUED, RUNNING, DONE, FAILED = "queued", "running", "done", "failed"

IngestFn = Callable[[Path, StageCallback], FileResult]  # (file, on_stage) -> result
TaskFn = Callable[[StageCallback], dict[str, Any]]  # M12: any other job (e.g. the knowledge-base reset) -> result


@dataclass
class Job:
    id: str
    file: str
    status: str = QUEUED
    stages: dict[str, dict[str, str]] = field(default_factory=dict)
    result: dict[str, Any] | None = None
    error: str = ""
    created: float = field(default_factory=time.time)
    finished: float | None = None
    order: tuple[str, ...] = STAGES  # M12: a task job has its own stages

    def __post_init__(self) -> None:
        if not self.stages:
            self.stages = {s: {"status": WAITING, "detail": ""} for s in self.order}

    def to_dict(self) -> dict[str, Any]:
        return {"job_id": self.id, "file": self.file, "status": self.status,
                "stages": [{"stage": s, **self.stages[s]} for s in self.order],
                "result": self.result, "error": self.error,
                "seconds": round((self.finished or time.time()) - self.created, 1)}


class JobStore(Protocol):
    def add(self, job: Job) -> None: ...

    def get(self, job_id: str) -> Job | None: ...

    def update(self, job_id: str, change: Callable[[Job], None]) -> None: ...


class InMemoryJobStore:
    """Keeps every unfinished job and the newest `keep` finished ones."""

    def __init__(self, keep: int) -> None:
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._keep = keep
        self._lock = threading.Lock()

    def add(self, job: Job) -> None:
        with self._lock:
            self._jobs[job.id] = job
            finished = [j.id for j in self._jobs.values() if j.status in (DONE, FAILED)]
            for old in finished[:max(0, len(finished) - self._keep)]:
                del self._jobs[old]

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return None if job is None else _copy(job)  # callers never see a half-updated job

    def update(self, job_id: str, change: Callable[[Job], None]) -> None:
        with self._lock:
            if job_id in self._jobs:
                change(self._jobs[job_id])


def _copy(job: Job) -> Job:
    return Job(job.id, job.file, job.status, {s: dict(v) for s, v in job.stages.items()},
               dict(job.result) if job.result else None, job.error, job.created, job.finished, job.order)


class JobRunner:
    def __init__(self, store: JobStore, ingest: IngestFn) -> None:
        self._store = store
        self._ingest = ingest
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ingest")

    def submit(self, path: Path) -> Job:
        job = Job(uuid.uuid4().hex[:12], path.name)
        self._store.add(job)
        self._pool.submit(self._run, job.id, path)
        return job

    def submit_task(self, name: str, stages: tuple[str, ...], task: TaskFn) -> Job:
        """M12: run any staged task on the same single worker, so it never overlaps an upload."""
        job = Job(uuid.uuid4().hex[:12], name, order=stages)
        self._store.add(job)
        self._pool.submit(self._run_task, job.id, task)
        return job

    def _on_stage(self, job_id: str) -> StageCallback:
        def on_stage(stage: str, status: str, detail: str) -> None:
            self._store.update(job_id, lambda j: j.stages.__setitem__(stage, {"status": status, "detail": detail}))
        return on_stage

    def _run(self, job_id: str, path: Path) -> None:
        self._store.update(job_id, lambda j: setattr(j, "status", RUNNING))
        try:
            result = self._ingest(path, self._on_stage(job_id))
            self._store.update(job_id, lambda j: _finish(j, result))
        except Exception as exc:  # noqa: BLE001 - the job shows the error; the API keeps running
            message = f"{type(exc).__name__}: {exc}"[:300]
            self._store.update(job_id, lambda j: _fail(j, message))

    def _run_task(self, job_id: str, task: TaskFn) -> None:
        self._store.update(job_id, lambda j: setattr(j, "status", RUNNING))
        try:
            result = task(self._on_stage(job_id))
            self._store.update(job_id, lambda j: _finish_task(j, result))
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {exc}"[:300]
            self._store.update(job_id, lambda j: _fail(j, message))

    def get(self, job_id: str):
        return self._store.get(job_id)

    def wait(self) -> None:
        """Tests: block until every queued job has run."""
        self._pool.submit(lambda: None).result()


def _finish_task(job: Job, result: dict[str, Any]) -> None:
    job.status, job.result, job.finished = DONE, result, time.time()


def _finish(job: Job, result: FileResult) -> None:
    job.status = FAILED if result.status == EMPTY else DONE
    job.error = "no text found in the file (scanned image? needs an OCR extractor)" if result.status == EMPTY else ""
    job.result = {"status": result.status, "source": result.source, "doc_no": result.doc_no,
                  "doc_type": result.doc_type, "passages": result.chunks, "fact_rows": result.facts,
                  "summarized": result.summarized}
    job.finished = time.time()


def _fail(job: Job, message: str) -> None:
    job.status, job.error, job.finished = FAILED, message, time.time()
