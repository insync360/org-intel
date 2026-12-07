r"""Take one document file out of the knowledge base, e.g. a test upload or a file added by mistake.

    .venv\Scripts\python scripts\remove_document.py M10-LIVE-UPLOAD-TEST.pdf

Removes its passages (Milvus) and its register and fact rows (Postgres), then flags the newest revision that is
left as the latest. If the file is in the uploads folder it is deleted there too; files in data/samples are never
touched (run ingest again to bring a sample back). On the server: ./dev.ps1 deploy runs it through the api container.
"""

import argparse
import sys

from org_intel.config.settings import get_settings
from org_intel.ingestion.factory import build_ingest_app
from org_intel.ingestion.pipeline import remove_document


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", help="the file name as the register shows it, e.g. SOP-QA-009.pdf")
    args = parser.parse_args()

    settings = get_settings()
    app = build_ingest_app(settings)
    try:
        doc_no = app.store.doc_no_of(args.source)
        if doc_no is None:
            print(f"Not stored: {args.source}")
            return 1
        latest = remove_document(args.source, doc_no, app.store, app.facts)
        print(f"Removed {args.source} ({doc_no}) from the search index and the facts database.")
        print(f"Latest revision of {doc_no} now: {latest}" if latest else f"No revision of {doc_no} is left.")
        upload = settings.upload_dir / args.source
        if upload.is_file() and upload.resolve().parent == settings.upload_dir.resolve():
            upload.unlink()
            print(f"Deleted the uploaded file {upload}.")
    finally:
        app.store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
