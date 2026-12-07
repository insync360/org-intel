"""Documents through the API (M8): the register, upload checks, and finding a file to serve.

Every read goes through Postgres as the reader role, so the access rule that guards answers also guards the
register and the files: a user never learns that a document above their level exists (404, not 403).
"""

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from org_intel.config.client_config import UploadsConfig

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,150}$")  # no folders, no "..", no spaces


class DocumentStore(Protocol):
    def list_documents(self, access_levels: list[str], department: str | None = None, doc_type: str | None = None,
                       latest: bool | None = None) -> list[dict[str, Any]]: ...

    def fact_totals(self, access_levels: list[str]) -> dict[str, dict[str, int]]: ...

    def document_visible(self, source: str, access_levels: list[str]) -> bool: ...

    def fact_rows(self, table: str, access_levels: list[str]) -> list[dict[str, Any]]: ...  # the graph (Part C)


class UploadRejected(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def check_upload(name: str, content: bytes, rules: UploadsConfig) -> None:
    """Refuse anything that isn't a sensibly named PDF within the size limit. Raises UploadRejected."""
    if not SAFE_NAME.fullmatch(name or "") or ".." in name:
        raise UploadRejected(400, "File name may only use letters, digits, '.', '_' and '-' (no folders)")
    if Path(name).suffix.lower() not in [e.lower() for e in rules.allowed_extensions]:
        raise UploadRejected(400, f"Only {', '.join(rules.allowed_extensions)} files can be added")
    if len(content) > rules.max_mb * 1024 * 1024:
        raise UploadRejected(413, f"File is larger than {rules.max_mb:g} MB")
    if not content.startswith(b"%PDF"):
        raise UploadRejected(400, "The file is not a PDF (its content doesn't start with %PDF)")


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
