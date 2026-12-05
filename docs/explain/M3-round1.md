# M3, Round 1: your part (OWNER WRITES)

> **Status:** done. At the owner's request Claude wrote `models.py` and `extractors.py` (commit `5168ce6`);
> all 19 tests pass. This page stays as the explanation of those two files. The full milestone is in `M3.md`.

## What you're building, in plain language
Before we can search documents, we need to **read** them. You're writing the first step of ingestion:
take a PDF file and turn it into a Python object (`Document`) holding the text of each page, the file's
fingerprint (hash) and its title.

```
SOP-QA-002.pdf ──► PdfExtractor.extract() ──► Document(source, path, file_hash, pages=[Page(1, "..."), ...], title)
```
In Round 2, I take your `Document`, fill in its metadata (doc type, version, latest or not…), cut it into
`Chunk`s, embed them and store them in Milvus.

## Files
| File | What to do |
|---|---|
| `src/org_intel/ingestion/models.py` | Turn `Page`, `Document`, `Chunk` into dataclasses. The exact fields are in the TODO comments |
| `src/org_intel/ingestion/extractors.py` | `Extractor` (abstract base class), `PdfExtractor`, a registry dict and `get_extractor()` |
| `tests/test_models.py` | 6 tests (don't edit: make them pass) |
| `tests/test_extractors.py` | 13 tests (don't edit: make them pass) |

Suggested order: `models.py` first (the extractor tests need it), then `extractors.py`.

## Ideas you'll practise
- **Dataclass**: a class that just holds data. `@dataclass` writes `__init__`, `__repr__` and `==` for you.
  Fields without a default must come before fields with one.
- **Abstract base class (ABC)**: a "contract" class. `Extractor` says "every extractor has `extract(path)`",
  but can't be used directly. `PdfExtractor` fulfils the contract. Later a `NemoExtractor` will too,
  and the pipeline won't notice the difference. That's the "swap a component, never rewrite" rule from `CLAUDE.md`.
- **Factory + registry**: `get_extractor("x.pdf")` looks up `".pdf"` in a dict and returns the right class.
  Adding Word support later = one new class + one dict line.
- **Hash**: SHA-256 of the file's bytes is a 64-character fingerprint. Same bytes → same hash, so in Round 2 the
  ingest script can skip files it has already stored. (M2 made the sample PDFs byte-identical on every run for this reason.)

## Hints (look these up rather than copying)
- `hashlib.sha256(data).hexdigest()`; `path.read_bytes()`
- `from pypdf import PdfReader`: `reader.pages`, `page.extract_text()` (can return `None`), `reader.metadata.title`
  (`reader.metadata` itself can be `None`)
- `enumerate(..., start=1)` numbers pages from 1
- `Path(path).suffix.lower()` gives `".pdf"`
- `from abc import ABC, abstractmethod`

## How to run
```powershell
./dev.ps1 test                                       # everything
.venv\Scripts\python -m pytest tests/test_models.py -v      # just one file, with names
.venv\Scripts\python -m pytest tests/test_extractors.py -v
```
All 19 tests pass.

## Check by hand afterwards
```powershell
.venv\Scripts\python -c "from pathlib import Path; from org_intel.ingestion.extractors import get_extractor; p=Path('data/samples/SPEC-HX-4421_RevB.pdf'); d=get_extractor(p).extract(p); print(d.title, d.file_hash[:12], len(d.pages)); print(d.pages[0].text[:300])"
```
You should see the title, a hash and the header line `Doc No: SPEC-HX-4421   Rev: B ...`. In Round 2 I read
the metadata from that line.

## Check your understanding
1. Why must `doc_no: str = ""` come *after* `title: str` in `Document`?
2. What does `Extractor(ABC)` with an `@abstractmethod` stop you from doing, and why is that useful here?
3. `get_extractor("REPORT.PDF")`: which steps pick `PdfExtractor`?
