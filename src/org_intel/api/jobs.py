"""Background upload jobs (M8): POST /documents queues one, GET /jobs/{id} shows its 7 stages live.

One worker thread runs one ingest at a time: simple, and it keeps us under the NVIDIA free tier's
~40 requests/minute. Jobs live in memory (`InMemoryJobStore`), so an API restart forgets them; the documents
themselves are already stored. A database-backed `JobStore` can replace it later without touching the routes.

M12.1: the server holds the whole queue, so it lives on when the page is closed or another tab is opened.
GET /jobs lists every job with a time estimate (`IngestTimer`, learned from the uploads that finished).
"""

import threading
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from org_intel.ingestion.pipeline import EMPTY, INGESTED, STAGES, WAITING, FileResult, StageCallback

QUEUED, RUNNING, DONE, FAILED = "queued", "running", "done", "failed"
UPLOAD, TASK = "upload", "task"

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
    kind: str = UPLOAD
    pages: int | None = None
    estimate: float | None = None  # seconds this job should take once it starts
    started: float | None = None

    def __post_init__(self) -> None:
        if not self.stages:
            self.stages = {s: {"status": WAITING, "detail": ""} for s in self.order}

    def remaining(self, now: float) -> float | None:
        """Seconds left for this job alone (None if unknown). A late job shows a few seconds, never less."""
        if self.status in (DONE, FAILED) or self.estimate is None:
            return 0.0 if self.status in (DONE, FAILED) else None
        if self.started is None:
            return self.estimate
        return max(self.estimate - (now - self.started), 5.0)

    def to_dict(self, eta: float | None = None) -> dict[str, Any]:
        begin = self.started or self.created
        return {"job_id": self.id, "file": self.file, "status": self.status, "kind": self.kind,
                "stages": [{"stage": s, **self.stages[s]} for s in self.order],
                "result": self.result, "error": self.error, "pages": self.pages,
                "estimate_seconds": None if self.estimate is None else round(self.estimate),
                "eta_seconds": None if eta is None else round(eta),
                "created": self.created,
                "seconds": round((self.finished or time.time()) - begin, 1)}


class JobStore(Protocol):
    def add(self, job: Job) -> None: ...

    def get(self, job_id: str) -> Job | None: ...

    def all(self) -> list[Job]: ...

    def update(self, job_id: str, change: Callable[[Job], None]) -> None: ...

    def forget(self, keep: Callable[[Job], bool]) -> int: ...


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

    def all(self) -> list[Job]:
        """Every job, oldest first (the order the worker runs them)."""
        with self._lock:
            return [_copy(j) for j in self._jobs.values()]

    def update(self, job_id: str, change: Callable[[Job], None]) -> None:
        with self._lock:
            if job_id in self._jobs:
                change(self._jobs[job_id])

    def forget(self, keep: Callable[[Job], bool]) -> int:
        """Drop every job `keep` says no to. Returns how many went."""
        with self._lock:
            gone = [i for i, j in self._jobs.items() if not keep(j)]
            for i in gone:
                del self._jobs[i]
            return len(gone)


def _copy(job: Job) -> Job:
    return Job(job.id, job.file, job.status, {s: dict(v) for s, v in job.stages.items()},
               dict(job.result) if job.result else None, job.error, job.created, job.finished, job.order,
               job.kind, job.pages, job.estimate, job.started)


class IngestTimer:
    """How long a document takes: base + per_page x pages.

    Starts from the config values; each finished upload is remembered (the last `keep`), and with two or more
    different page counts a straight line is fitted through them. Thread-safe: the worker records, routes read.
    """

    def __init__(self, base: float, per_page: float, keep: int) -> None:
        self._default = (base, per_page)
        self._seen: deque[tuple[int, float]] = deque(maxlen=keep)
        self._lock = threading.Lock()

    def record(self, pages: int | None, seconds: float) -> None:
        if pages and pages > 0 and seconds > 0:
            with self._lock:
                self._seen.append((pages, seconds))

    def rates(self) -> tuple[float, float]:
        with self._lock:
            seen = list(self._seen)
        if not seen:
            return self._default
        base, per_page = self._default
        xs = [p for p, _ in seen]
        if len(set(xs)) >= 2:  # least squares through (pages, seconds)
            mx, my = sum(xs) / len(xs), sum(s for _, s in seen) / len(seen)
            slope = sum((p - mx) * (s - my) for p, s in seen) / sum((p - mx) ** 2 for p in xs)
            if slope > 0:
                per_page = slope
                return max(my - slope * mx, 0.0), per_page
        # one page count only: keep the per-page rate, learn the base
        return max(sum(s - per_page * p for p, s in seen) / len(seen), 1.0), per_page

    def estimate(self, pages: int | None) -> float:
        base, per_page = self.rates()
        return base + per_page * (pages if pages and pages > 0 else 1)


def with_eta(jobs: list[Job], now: float | None = None) -> list[tuple[Job, float | None]]:
    """Each job with the seconds until it is finished: its own time left plus that of every job ahead of it.
    An unknown estimate (e.g. a reset) makes every later one unknown too."""
    now = time.time() if now is None else now
    out: list[tuple[Job, float | None]] = []
    total: float | None = 0.0
    for job in jobs:
        left = job.remaining(now)
        if job.status in (DONE, FAILED):
            out.append((job, None))
            continue
        total = None if total is None or left is None else total + left
        out.append((job, total))
    return out


class JobRunner:
    def __init__(self, store: JobStore, ingest: IngestFn, timer: IngestTimer | None = None) -> None:
        self._store = store
        self._ingest = ingest
        self._timer = timer or IngestTimer(15, 4, 20)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ingest")

    def submit(self, path: Path, pages: int | None = None) -> Job:
        job = Job(uuid.uuid4().hex[:12], path.name, pages=pages, estimate=self._timer.estimate(pages))
        self._store.add(job)
        self._pool.submit(self._run, job.id, path)
        return job

    def submit_task(self, name: str, stages: tuple[str, ...], task: TaskFn) -> Job:
        """M12: run any staged task on the same single worker, so it never overlaps an upload."""
        job = Job(uuid.uuid4().hex[:12], name, order=stages, kind=TASK)
        self._store.add(job)
        self._pool.submit(self._run_task, job.id, task)
        return job

    def _on_stage(self, job_id: str) -> StageCallback:
        def on_stage(stage: str, status: str, detail: str) -> None:
            self._store.update(job_id, lambda j: j.stages.__setitem__(stage, {"status": status, "detail": detail}))
        return on_stage

    def _start(self, job_id: str) -> None:
        def change(j: Job) -> None:
            j.status, j.started = RUNNING, time.time()
        self._store.update(job_id, change)

    def _run(self, job_id: str, path: Path) -> None:
        self._start(job_id)
        try:
            result = self._ingest(path, self._on_stage(job_id))
            self._store.update(job_id, lambda j: _finish(j, result))
            job = self._store.get(job_id)
            if job and result.status == INGESTED and job.started and job.finished:  # a skipped copy is not timed
                self._timer.record(job.pages, job.finished - job.started)
        except Exception as exc:  # noqa: BLE001 - the job shows the error; the API keeps running
            message = f"{type(exc).__name__}: {exc}"[:300]
            self._store.update(job_id, lambda j: _fail(j, message))

    def _run_task(self, job_id: str, task: TaskFn) -> None:
        self._start(job_id)
        try:
            result = task(self._on_stage(job_id))
            self._store.update(job_id, lambda j: _finish_task(j, result))
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {exc}"[:300]
            self._store.update(job_id, lambda j: _fail(j, message))

    def get(self, job_id: str):
        return self._store.get(job_id)

    def forget(self, job_id: str) -> None:
        self._store.forget(lambda j: j.id != job_id)

    def forget_finished_uploads(self) -> int:
        """M12.1: after the knowledge base is emptied, finished uploads describe documents that are gone."""
        return self._store.forget(lambda j: j.kind != UPLOAD or j.status not in (DONE, FAILED))

    def eta_of(self, job_id: str) -> float | None:
        return next((eta for job, eta in with_eta(self._store.all()) if job.id == job_id), None)

    def list(self, kind: str | None = None) -> list[dict[str, Any]]:
        """Every remembered job, newest first, each with its time to finish."""
        rows = [job.to_dict(eta) for job, eta in with_eta(self._store.all()) if kind is None or job.kind == kind]
        return rows[::-1]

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
