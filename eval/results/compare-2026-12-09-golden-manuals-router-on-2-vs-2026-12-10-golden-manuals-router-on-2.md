# Comparison: `2026-12-09-golden-manuals-router-on-2` (A) vs `2026-12-10-golden-manuals-router-on-2` (B)

A: router **on**, git `3b3d5d6`.  B: router **on**, git `c5c0480`.  Same golden set: 17 vs 17 questions.

## Headline (A → B)

| measure | A → B |
|---|---|
| Correct | 15/16 → **16/16** |
| Partial | 1 → **0** |
| Wrong | 0 |
| False declines | 0 |
| Correct declines | 1/1 |
| Precision@k | 0.988 |
| Faithful | 16/16 |
| Latency p50 / p95 (s; cache on → on) | 6.14 / 32.75 → **12.7 / 59.48** |

## Per failure type (A → B)

| failure type | n | correct | partial | wrong | false declines | correct declines | routes in B |
|---|---|---|---|---|---|---|---|
| doc_says | 6 | 6/6 | 0 | 0 | 0 | - | search 6 |
| dense_spec | 3 | 3/3 | 0 | 0 | 0 | - | search 3 |
| chunk_cut | 4 | 4/4 | 0 | 0 | 0 | - | search 4 |
| table | 1 | 0/1 → **1/1** | 1 → **0** | 0 | 0 | - | search 1 |
| params | 1 | 1/1 | 0 | 0 | 0 | - | search 1 |
| code | 1 | 1/1 | 0 | 0 | 0 | - | search 1 |
| unanswerable | 1 | - | 0 | 0 | 0 | 1/1 | search 1 |

## Better in B (1)

- **M11** `table` partial → **correct** (route `search`): What are the probable causes when the HRT display reads Indr dn?

## Regressions on Q01–Q40 (0)

None: every regression-set question is as good as in A or better.

## Worse in B, new questions (0)

None.
