"""Ingest a folder of documents into Milvus and print a summary per doc type.

    .venv\\Scripts\\python scripts\\ingest.py data\\samples            # run twice: 2nd run skips every file
    .venv\\Scripts\\python scripts\\ingest.py data\\samples --rebuild  # drop the collection first, re-ingest all

Needs the databases running (./dev.ps1 up) and the NVIDIA key in .env.
Embeddings are cached in data/cache, so a rebuild of unchanged files makes no new API calls.
"""

import argparse
import sys
import time
from pathlib import Path

from org_intel.clients.nvidia import build_nvidia_clients
from org_intel.config.client_config import load_client_config
from org_intel.config.settings import get_nvidia_settings, get_settings
from org_intel.ingestion.pipeline import EMPTY, INGESTED, SKIPPED, IngestReport, ingest_folder
from org_intel.stores.milvus_store import MilvusChunkStore


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path, help="folder with the documents, e.g. data/samples")
    parser.add_argument("--rebuild", action="store_true", help="drop the collection and ingest everything again")
    return parser.parse_args()


def print_report(report: IngestReport, store: MilvusChunkStore, seconds: float) -> None:
    print(f"\n{'doc type':<11} {'ingested':>8} {'skipped':>8} {'empty':>6} {'new chunks':>11} {'stored':>7}")
    for doc_type, row in report.by_doc_type().items():
        stored = store.count(f'doc_type == "{doc_type}"')
        print(f"{doc_type:<11} {row[INGESTED]:>8} {row[SKIPPED]:>8} {row[EMPTY]:>6} {row['chunks']:>11} {stored:>7}")
    total_new = sum(f.chunks for f in report.files)
    print(f"{'total':<11} {report.count(INGESTED):>8} {report.count(SKIPPED):>8} {report.count(EMPTY):>6} "
          f"{total_new:>11} {store.count():>7}")
    print(f"\nis_latest flags changed: {report.latest_updates} chunks.  Took {seconds:.1f} s.")
    for f in report.files:
        if f.status == EMPTY:
            print(f"WARNING: no text found in {f.source} (scanned image? needs an OCR extractor)")


def main() -> int:
    args = parse_args()
    if not args.folder.is_dir():
        print(f"Not a folder: {args.folder}")
        return 1

    settings = get_settings()
    config = load_client_config(settings.client_config_path)
    clients = build_nvidia_clients(get_nvidia_settings())
    store = MilvusChunkStore(settings.milvus_uri, settings.milvus_collection)
    try:
        if args.rebuild:
            print(f"Dropping collection '{store.collection}'")
            store.drop()
        start = time.perf_counter()
        report = ingest_folder(args.folder, config, store, clients.embedder)
        print_report(report, store, time.perf_counter() - start)
        print(f"Embedding API calls: {clients.cache.misses} new, {clients.cache.hits} from cache")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
