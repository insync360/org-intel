# Evaluation 2026-12-10-golden-manuals-router-on

17 questions (16 answerable, 1 unanswerable).  Access level `confidential`.  Judge: `nvidia/nemotron-3.5-super-vl-120b-a12b`.  Router: **on**.  Memory: **on**.  Cache: **on**.  Git `c5c0480`.

## Headline

| measure | value |
|---|---|
| Answer accuracy (judge: correct) | **15/16** (partial 1, wrong 0, judge errors 0) |
| Recall@5 | 1.00 |
| Precision@5 (share of the passages read that come from a right document) | 0.99 |
| MRR without → with reranker | 1.00 → 1.00 |
| Key facts present | 0.97 |
| Citation points to a right document | 16/16 |
| Faithful (every claim in the sources given) | **15/16** (partly 1, unfaithful 0, judge errors 0) |
| Latency per question p50 / p95 | 16.9 s / 37.2 s (answers from the cache: not real latency, 1 retries after 429/5xx) |
| Correct declines (unanswerable said "not found") | 1/1 |
| False declines (answerable said "not found") | 0/16 |
| Routes used | search 17 |

## Scorecard per failure type

| failure type | n | recall@5 | MRR hybrid | MRR rerank | correct | partial | wrong | key facts | cites ok | false declines | correct declines | routes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| doc_says | 6 | 1.00 | 1.00 | 1.00 | 6/6 | 0 | 0 | 1.00 | 6/6 | 0/6 | - | search 6 |
| dense_spec | 3 | 1.00 | 1.00 | 1.00 | 3/3 | 0 | 0 | 1.00 | 3/3 | 0/3 | - | search 3 |
| chunk_cut | 4 | 1.00 | 1.00 | 1.00 | 4/4 | 0 | 0 | 1.00 | 4/4 | 0/4 | - | search 4 |
| table | 1 | 1.00 | 1.00 | 1.00 | 0/1 | 1 | 0 | 0.50 | 1/1 | 0/1 | - | search 1 |
| params | 1 | 1.00 | 1.00 | 1.00 | 1/1 | 0 | 0 | 1.00 | 1/1 | 0/1 | - | search 1 |
| code | 1 | 1.00 | 1.00 | 1.00 | 1/1 | 0 | 0 | 1.00 | 1/1 | 0/1 | - | search 1 |
| unanswerable | 1 | - | - | - | - | 0 | 0 | - | - | - | 1/1 | search 1 |

## Not right (1): the to-do list

- **M11** `table` **partial** (route `search`): What are the probable causes when the HRT display reads Indr dn?
  - expected: The platter is not fully up (HRT320FB only), which can be caused by low air pressure; check air pressure (60 psi minimum) and check platter clearance or excessive workpiece weight.
  - got: The probable causes when the HRT display reads **Indr dn** are: - Platter not fully up (HRT320FB only), which can be caused by low air pressure [2] - Insufficient air pressure [1] - Platter face prevented from lifting [1] - Excessive weight of workpiece [1]
  - why: All listed causes match the reference with no contradictions, but the 60 psi minimum air pressure specification is missing.

## Claims without a source (1)

- **M11** partly (route `search`): Excessive weight of workpiece
