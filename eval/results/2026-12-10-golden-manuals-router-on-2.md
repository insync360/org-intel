# Evaluation 2026-12-10-golden-manuals-router-on-2

17 questions (16 answerable, 1 unanswerable).  Access level `confidential`.  Judge: `nvidia/nemotron-3.5-super-vl-120b-a12b`.  Router: **on**.  Memory: **on**.  Cache: **on**.  Git `c5c0480`.

## Headline

| measure | value |
|---|---|
| Answer accuracy (judge: correct) | **16/16** (partial 0, wrong 0, judge errors 0) |
| Recall@5 | 1.00 |
| Precision@5 (share of the passages read that come from a right document) | 0.99 |
| MRR without → with reranker | 1.00 → 1.00 |
| Key facts present | 1.00 |
| Citation points to a right document | 16/16 |
| Faithful (every claim in the sources given) | **16/16** (partly 0, unfaithful 0, judge errors 0) |
| Latency per question p50 / p95 | 12.7 s / 59.5 s (answers from the cache: not real latency) |
| Correct declines (unanswerable said "not found") | 1/1 |
| False declines (answerable said "not found") | 0/16 |
| Routes used | search 17 |

## Scorecard per failure type

| failure type | n | recall@5 | MRR hybrid | MRR rerank | correct | partial | wrong | key facts | cites ok | false declines | correct declines | routes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| doc_says | 6 | 1.00 | 1.00 | 1.00 | 6/6 | 0 | 0 | 1.00 | 6/6 | 0/6 | - | search 6 |
| dense_spec | 3 | 1.00 | 1.00 | 1.00 | 3/3 | 0 | 0 | 1.00 | 3/3 | 0/3 | - | search 3 |
| chunk_cut | 4 | 1.00 | 1.00 | 1.00 | 4/4 | 0 | 0 | 1.00 | 4/4 | 0/4 | - | search 4 |
| table | 1 | 1.00 | 1.00 | 1.00 | 1/1 | 0 | 0 | 1.00 | 1/1 | 0/1 | - | search 1 |
| params | 1 | 1.00 | 1.00 | 1.00 | 1/1 | 0 | 0 | 1.00 | 1/1 | 0/1 | - | search 1 |
| code | 1 | 1.00 | 1.00 | 1.00 | 1/1 | 0 | 0 | 1.00 | 1/1 | 0/1 | - | search 1 |
| unanswerable | 1 | - | - | - | - | 0 | 0 | - | - | - | 1/1 | search 1 |

## Not right (0): the to-do list

Everything correct.
