# Architecture

Same flow in the demo and in production:
**Documents → extract → classify → chunk + structure → store → route → retrieve → rerank → answer with citations (or decline)**

Core principle: **move work from question time to ingestion time.** The more structure we extract when documents arrive (fields, yes/no attributes, versions, summaries), the less retrieval has to guess.

## Layer 1 — Ingestion (when documents arrive)
```
Parse → Classify → Chunk → Metadata ─┬→ Summary ─→ Embed (chunks + summaries) → Milvus
                                     ├→ Structured extraction (fields, yes/no) → Postgres
                                     ├→ Tables → Postgres
                                     └→ Entities → Neo4j
```
| # | Stage | Who | How |
|---|---|---|---|
| 1 | Parse | NVIDIA (later) | v1: our `PdfExtractor` (pypdf). Later: NeMo Retriever Library (layout, tables, charts, OCR) as a new extractor class |
| 2 | Classify doc type | Us | Rules (folder, filename like `SOP-*`); one cheap LLM call if unsure → picks the profile |
| 3 | Chunk | Us | Per-type chunkers: SOPs by heading, specs as key-value, default token splitter |
| 4 | Metadata | Us | department, doc_type, date, version, is_latest, access_level, source, page on every chunk |
| 5 | Structured extraction | Us + Nemotron | Key fields + yes/no attributes per document → Postgres |
| 6 | Document summary | Nemotron | One summary per document, stored and embedded |
| 7 | Tables → SQL | Us | Table rows → Postgres |
| 8 | Entities → graph | Us + Nemotron | Schema-constrained extraction → merge duplicates → Neo4j (later) |
| 9 | Embed | NVIDIA | `nemotron-3.5-embed-1b`, document (passage) mode |

## Layer 2 — Storage
| Store | Holds | Answers |
|---|---|---|
| Milvus | Chunks + summaries (dense vectors + BM25) | What a document says, themes |
| Postgres | Tables, extracted fields, yes/no attributes, metadata | Totals, trends, negation, versions |
| Neo4j | Entities + relations (supplies, used_in, supersedes…) | Multi-hop |
| Files | Originals (+ page images later) | Citations |

## Layer 3 — Query (when a user asks)
| # | Stage | Who | How |
|---|---|---|---|
| 1 | Guardrails in | NVIDIA (later) | NeMo Guardrails |
| 2 | Route | Us + Nemotron | vector / SQL / graph / summaries / exact lookup |
| 3 | Decompose | Us + Nemotron | Split multi-hop questions (later) |
| 4 | Exact lookup | Us | Part code / machine ID in the question → filter or SQL |
| 5 | Embed query | NVIDIA | Same embedding model, query mode |
| 6 | Hybrid retrieval | Us | Milvus dense + BM25, filters: latest version only, user's access level |
| 7 | Rerank | NVIDIA | `nemotron-3.5-rerank-8b` → top N (N tested at 3/5/10) |
| 8 | Decline check | Us | Top rerank score below threshold → "not found in the documents" |
| 9 | Generate | NVIDIA | Nemotron LLM, strict "answer only from sources" prompt |
| 10 | Citation check | Us | Every citation must support the answer |
| 11 | Guardrails out | NVIDIA (later) | NeMo Guardrails |

## Layer 4 — Evaluation
- Golden set: questions tagged by failure type; 10–15% unanswerable
- Retrieval: Recall@5, MRR (with vs without reranker)
- Answers: faithfulness, correctness, citation accuracy (LLM judge)
- Scorecard per failure type + correct-decline and false-decline rates

Failure types: `doc_says`, `exact_id`, `numbers`, `multi_hop`, `global_summary`, `negation`, `version`, `visual`, `layout`, `unanswerable`

## Layer 5 — Serving
| | Demo | Production |
|---|---|---|
| API | FastAPI: `/ask`, `/ask/stream` (live trace), `/documents` (register, upload), `/jobs/{id}`, `/documents/{file}/file`, `/graph`, `/eval/runs`, `/eval/latest`, `/eval/compare` | Same, behind SSO |
| UI | M9: React web app (`web/`): Ask with the live route (`POST /ask/stream`), Knowledge (register, upload, graph), Proof, How it works. Streamlit stays at `/classic` | Any front end on the same API, behind SSO |
| Deploy | docker-compose; M10: one AWS EC2 (t4g.xlarge) with `docker-compose.prod.yml`, Caddy for HTTPS; M12: in-app sign-in (users + sessions in Postgres schema `app`, role → access level on the server), saved chats; `./dev.ps1 deploy` | Kubernetes, self-hosted NIMs, SSO |
| Models | build.nvidia.com free API (dev only) | Client's GPUs / paid NIMs |

## Per-client config (example)
```yaml
client: acme-manufacturing
doc_types:
  sop:       { match: "SOP-*",  chunker: by_heading, max_tokens: 800 }
  spec:      { match: "*spec*", chunker: key_value,  keyword_boost: true }
  qc_report:
    match: "QC-*"
    structured:            # facts -> a Postgres table (M6); the LLM fills the typed columns at ingestion
      table: defects
      rows: many
      columns: { period: {type: month}, machine: {type: text}, defect_type: {type: text}, defect_count: {type: int} }
  contract:
    match: "CTR-*"
    structured:
      table: contracts
      rows: one
      columns: { supplier: {type: text}, has_warranty_clause: {type: bool}, warranty_months: {type: int} }
metadata: [department, doc_type, date, version, is_latest, access_level]
```
