# Evaluation 2026-12-07-router-on-no-cache

54 questions (48 answerable, 6 unanswerable).  Access level `confidential`.  Judge: `off`.  Router: **on**.  Memory: **on**.  Cache: **off**.  Git `4739eb7`.

## Headline

| measure | value |
|---|---|
| Answer accuracy (judge: correct) | n/a: judge off (`--no-judge`) |
| Recall@5 | 0.87 |
| Precision@5 (share of the passages read that come from a right document) | 0.67 |
| MRR without → with reranker | 0.96 → 0.96 |
| Key facts present | 0.90 |
| Citation points to a right document | 46/46 |
| Faithful (every claim in the sources given) | n/a: judge off |
| Latency per question p50 / p95 | 10.2 s / 24.7 s (real model calls) |
| Correct declines (unanswerable said "not found") | 6/6 |
| False declines (answerable said "not found") | 2/48 |
| Routes used | search 30, sql 23, summary 1 |
| Follow-ups read correctly (rewrite names what they refer to) | 7/7 |

## Scorecard per failure type

| failure type | n | recall@5 | MRR hybrid | MRR rerank | correct | partial | wrong | key facts | cites ok | false declines | correct declines | routes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| doc_says | 6 | 1.00 | 1.00 | 1.00 | 0/6 | 0 | 0 | 1.00 | 6/6 | 0/6 | - | search 6 |
| exact_id | 5 | 1.00 | 1.00 | 1.00 | 0/5 | 0 | 0 | 1.00 | 5/5 | 0/5 | - | search 5 |
| numbers | 8 | 0.84 | 1.00 | 1.00 | 0/8 | 0 | 0 | 1.00 | 8/8 | 0/8 | - | sql 8 |
| multi_hop | 4 | 0.88 | 1.00 | 1.00 | 0/4 | 0 | 0 | 0.75 | 4/4 | 0/4 | - | search 3, sql 1 |
| global_summary | 5 | 0.68 | 1.00 | 1.00 | 0/5 | 0 | 0 | 1.00 | 5/5 | 0/5 | - | sql 4, summary 1 |
| negation | 6 | 0.54 | 0.71 | 0.71 | 0/6 | 0 | 0 | 1.00 | 6/6 | 0/6 | - | sql 6 |
| version | 4 | 1.00 | 1.00 | 1.00 | 0/4 | 0 | 0 | 1.00 | 4/4 | 0/4 | - | search 4 |
| visual | 2 | 1.00 | 1.00 | 1.00 | 0/2 | 0 | 0 | 0.00 | - | 2/2 | - | search 2 |
| layout | 2 | 1.00 | 1.00 | 1.00 | 0/2 | 0 | 0 | 1.00 | 2/2 | 0/2 | - | search 2 |
| unanswerable | 5 | - | - | - | - | 0 | 0 | - | - | - | 5/5 | search 5 |
| follow_up | 7 | 1.00 | 1.00 | 1.00 | 0/6 | 0 | 0 | 0.67 | 6/6 | 0/6 | 1/1 | search 3, sql 4 |

## Not right (2): the to-do list

- **Q32** `visual` **false_decline** (route `search`): What was the first-pass yield of Line 2 in September 2026?
  - expected: 93.8%.
  - got: Not found in the documents.
  - why: declined (llm_not_found)
- **Q33** `visual` **false_decline** (route `search`): What was the scrap cost for HX-4412 in November 2026?
  - expected: 4850 EUR (the highest of the three parts).
  - got: Not found in the documents.
  - why: declined (llm_not_found)
