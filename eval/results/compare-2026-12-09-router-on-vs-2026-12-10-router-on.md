# Comparison: `2026-12-09-router-on` (A) vs `2026-12-10-router-on` (B)

A: router **on**, git `3b3d5d6`.  B: router **on**, git `c5c0480`.  Same golden set: 54 vs 54 questions.

## Headline (A → B)

| measure | A → B |
|---|---|
| Correct | 36/48 → **34/48** |
| Partial | 10 |
| Wrong | 0 → **1** |
| False declines | 2 → **3** |
| Correct declines | 6/6 |
| Precision@k | 0.671 → **0.704** |
| Faithful | 44/46 → **43/45** |
| Latency p50 / p95 (s; cache on → on) | 0.56 / 9.27 → **10.84 / 41.71** |

## Per failure type (A → B)

| failure type | n | correct | partial | wrong | false declines | correct declines | routes in B |
|---|---|---|---|---|---|---|---|
| doc_says | 6 | 4/6 | 2 | 0 | 0 | - | search 6 |
| exact_id | 5 | 5/5 | 0 | 0 | 0 | - | search 5 |
| numbers | 8 | 8/8 → **7/8** | 0 | 0 → **1** | 0 | - | search 2, sql 6 |
| multi_hop | 4 | 2/4 → **1/4** | 2 | 0 | 0 → **1** | - | search 3, sql 1 |
| global_summary | 5 | 5/5 | 0 | 0 | 0 | - | sql 4, summary 1 |
| negation | 6 | 5/6 | 1 | 0 | 0 | - | sql 6 |
| version | 4 | 2/4 | 2 | 0 | 0 | - | search 4 |
| visual | 2 | 0/2 | 0 | 0 | 2 | - | search 2 |
| layout | 2 | 1/2 | 1 | 0 | 0 | - | search 2 |
| unanswerable | 5 | - | 0 | 0 | 0 | 5/5 | search 5 |
| follow_up | 7 | 4/6 | 2 | 0 | 0 | 1/1 | search 4, sql 3 |

## Better in B (0)

None.

## Regressions on Q01–Q40 (1)

- **Q17** `multi_hop` correct → **false_decline** (route `search`): Who supplies the gasket used on HX-4421, and how long is their warranty?
  - got: Not found in the documents.; why: declined (llm_not_found)

## Worse in B, new questions (1)

- **Q43** `numbers` correct → **wrong** (route `search`): Which machine recorded the most defects in total from January to November 2026?
  - got: Based on the available reports (January, July, September, October, and November 2026), CNC-07 recorded the most defects with 48 total: Jan 8 [2], Jul 9 [4], Sep 11 [5], Oct 14 [3], Nov 6 [1]. Other av; why: The reference states ASSY-1 recorded the most defects with 122 total, but the assistant names CNC-07 with 48 and claims the January–November total cannot be determined, contradicting the reference.
