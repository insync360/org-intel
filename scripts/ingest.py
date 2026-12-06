r"""Ingest a folder of documents into Milvus + Postgres and print a summary per doc type.

    .venv\Scripts\python scripts\ingest.py data\samples            # run twice: 2nd run skips every file
    .venv\Scripts\python scripts\ingest.py data\samples --rebuild  # drop both stores first, re-ingest all

Per document: chunks + embeddings -> Milvus. Since M6 also a summary (-> Milvus + Postgres) and
structured facts (-> the Postgres tables configured per doc type).
Needs the databases running (./dev.ps1 up) and the NVIDIA key in .env.
Every model call is cached in data/cache, so a rebuild of unchanged files makes no new API calls.
"""

import argparse
import sys
import time
from pathlib import Path

from org_intel.clients.nvidia import build_nvidia_clients
from org_intel.config.client_config import load_client_config
from org_intel.config.settings import get_nvidia_settings, get_settings
from org_intel.ingestion.pipeline import EMPTY, INGESTED, SKIPPED, Enrichment, IngestReport, ingest_folder
from org_intel.ingestion.structured import StructuredExtractor, Summarizer
from org_intel.stores.milvus_store import MilvusChunkStore
from org_intel.stores.postgres_store import DOCUMENTS_TABLE, PostgresStore, build_postgres_store


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path, help="folder with the documents, e.g. data/samples")
    parser.add_argument("--rebuild", action="store_true", help="drop both stores and ingest everything again")
    return parser.parse_args()


def print_facts(report: IngestReport, facts: PostgresStore) -> None:
    summaries = sum(f.summarized for f in report.files)
    print(f"\nPostgres: {facts.count(DOCUMENTS_TABLE)} documents; this run wrote {summaries} summaries and "
          f"{sum(f.facts for f in report.files)} fact rows.")
    for name in facts.tables():
        print(f"  table {name:<10} {facts.count(name):>5} rows")
    for f in report.files:
        for reason in f.dropped:
            print(f"  dropped in {f.source}: {reason}")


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
    facts = build_postgres_store(settings, config)
    llm = getattr(clients, config.enrichment.model)
    summarizer = Summarizer(llm, config.enrichment) if config.enrichment.summaries else None
    enrichment = Enrichment(facts, StructuredExtractor(llm, config.enrichment), summarizer)
    try:
        if args.rebuild:
            print(f"Dropping collection '{store.collection}' and Postgres schema '{settings.postgres_schema}'")
            store.drop()
            facts.drop()
        start = time.perf_counter()
        report = ingest_folder(args.folder, config, store, clients.embedder, enrichment)
        print_report(report, store, time.perf_counter() - start)
        print_facts(report, facts)
        print(f"\nModel API calls: {clients.cache.misses} new, {clients.cache.hits} from cache")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
