"""Documents through the API (M8): the register, upload checks, and finding a file to serve.

Every read goes through Postgres as the reader role, so the access rule that guards answers also guards the
register and the files: a user never learns that a document above their level exists (404, not 403).
"""

import re
import shutil
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Protocol

from org_intel.config.client_config import UploadsConfig

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,150}$")  # no folders, no "..", no spaces


class DocumentStore(Protocol):
    def list_documents(self, access_levels: list[str], department: str | None = None, doc_type: str | None = None,
                       latest: bool | None = None) -> list[dict[str, Any]]: ...

    def fact_totals(self, access_levels: list[str]) -> dict[str, dict[str, int]]: ...

    def document_visible(self, source: str, access_levels: list[str]) -> bool: ...

    def document_summaries(self, access_levels: list[str], limit: int) -> list[dict[str, Any]]: ...  # M12.1 intro

    def fact_rows(self, table: str, access_levels: list[str]) -> list[dict[str, Any]]: ...  # the graph (Part C)


class UploadRejected(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


MB = 1024 * 1024
CHUNK = MB  # an upload is copied to disk 1 MB at a time: a file of any size never sits in memory
PDF_MAGIC = b"%PDF"


def check_name(name: str, rules: UploadsConfig) -> None:
    """Refuse a name with folders, odd characters or the wrong extension. Raises UploadRejected."""
    if not SAFE_NAME.fullmatch(name or "") or ".." in name:
        raise UploadRejected(400, "File name may only use letters, digits, '.', '_' and '-' (no folders)")
    if Path(name).suffix.lower() not in [e.lower() for e in rules.allowed_extensions]:
        raise UploadRejected(400, f"Only {', '.join(rules.allowed_extensions)} files can be added")


def check_upload(name: str, content: bytes, rules: UploadsConfig) -> None:
    """The same checks as `save_upload`, on bytes already in memory."""
    check_name(name, rules)
    if rules.max_mb is not None and len(content) > rules.max_mb * MB:
        raise UploadRejected(413, f"File is larger than {rules.max_mb:g} MB")
    if not content.startswith(PDF_MAGIC):
        raise UploadRejected(400, "The file is not a PDF (its content doesn't start with %PDF)")


def free_bytes(folder: Path) -> int:
    return shutil.disk_usage(folder).free


def save_upload(name: str, source: BinaryIO, folder: Path, rules: UploadsConfig,
                free: Callable[[Path], int] = free_bytes) -> Path:
    """Copy an upload into `folder` in 1 MB pieces, checking it on the way. Raises UploadRejected.

    - No size limit unless `uploads.max_mb` is set; instead the disk must keep `uploads.min_free_mb` free (507).
    - It is written to a hidden `.part` file first and renamed when complete, so a half-sent file is never ingested.
    """
    check_name(name, rules)
    head = source.read(len(PDF_MAGIC))
    if head != PDF_MAGIC:
        raise UploadRejected(400, "The file is not a PDF (its content doesn't start with %PDF)")
    folder.mkdir(parents=True, exist_ok=True)
    limit = rules.max_mb * MB if rules.max_mb is not None else None
    reserve = rules.min_free_mb * MB
    part = folder / f".{name}.part"
    try:
        with part.open("wb") as out:
            out.write(head)
            size = len(head)
            while chunk := source.read(CHUNK):
                size += len(chunk)
                if limit is not None and size > limit:
                    raise UploadRejected(413, f"File is larger than {rules.max_mb:g} MB")
                if free(folder) - len(chunk) < reserve:
                    raise UploadRejected(507, f"The server's disk is nearly full (it keeps {rules.min_free_mb} MB "
                                              "free). Remove old documents or give the server a bigger disk.")
                out.write(chunk)
        return part.replace(folder / name)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def count_pages(path: Path) -> int | None:
    """Pages in a PDF, for the time estimate. None if it can't be read (the ingest will say why)."""
    try:
        from pypdf import PdfReader

        return len(PdfReader(path).pages)
    except Exception:  # noqa: BLE001 - only an estimate
        return None


def find_file(source: str, folders: list[Path]) -> Path | None:
    """The stored file with exactly this name in one of `folders` (first match), never anything outside them."""
    if not SAFE_NAME.fullmatch(source) or ".." in source:
        return None
    for folder in folders:
        root = folder.resolve()
        if not root.is_dir():
            continue
        for path in root.iterdir():  # exact name match within the folder: no path is built from user input
            if path.name == source and path.is_file():
                return path
    return None


@dataclass
class Register:
    documents: list[dict[str, Any]]
    totals: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"documents": self.documents, "totals": self.totals}


def build_register(store: DocumentStore, levels: list[str], department: str | None, doc_type: str | None,
                   latest: bool | None) -> Register:
    rows = store.list_documents(levels, department, doc_type, latest)
    documents = [{**row, "date": str(row["date"]) if row.get("date") else "",
                  "status": "latest" if row["is_latest"] else "superseded"} for row in rows]
    every = store.list_documents(levels, latest=True)  # totals count what the user can see, latest revisions
    totals = {"documents": len(every), "by_type": dict(Counter(r["doc_type"] for r in every)),
              "by_department": dict(Counter(r["department"] for r in every)), "facts": store.fact_totals(levels)}
    return Register(documents, totals)
