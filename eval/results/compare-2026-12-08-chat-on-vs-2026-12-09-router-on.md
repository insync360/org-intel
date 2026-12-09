# Comparison: `2026-12-08-router-on` (A) vs `2026-12-09-router-on` (B)

A: router **on**, git `8142421`.  B: router **on**, git `3b3d5d6`.  Same golden set: 54 vs 54 questions.

## Headline (A → B)

| measure | A → B |
|---|---|
| Correct | 35/48 → **36/48** |
| Partial | 11 → **10** |
| Wrong | 0 |
| False declines | 2 |
| Correct declines | 6/6 |
| Precision@k | 0.671 |
| Faithful | 44/46 |
| Latency p50 / p95 (s; cache on → on) | 2.75 / 9.81 → **0.56 / 9.27** |

## Per failure type (A → B)

| failure type | n | correct | partial | wrong | false declines | correct declines | routes in B |
|---|---|---|---|---|---|---|---|
| doc_says | 6 | 4/6 | 2 | 0 | 0 | - | search 6 |
| exact_id | 5 | 5/5 | 0 | 0 | 0 | - | search 5 |
| numbers | 8 | 8/8 | 0 | 0 | 0 | - | sql 8 |
| multi_hop | 4 | 2/4 | 2 | 0 | 0 | - | search 3, sql 1 |
| global_summary | 5 | 5/5 | 0 | 0 | 0 | - | sql 4, summary 1 |
| negation | 6 | 5/6 | 1 | 0 | 0 | - | sql 6 |
| version | 4 | 2/4 | 2 | 0 | 0 | - | search 4 |
| visual | 2 | 0/2 | 0 | 0 | 2 | - | search 2 |
| layout | 2 | 0/2 → **1/2** | 2 → **1** | 0 | 0 | - | search 2 |
| unanswerable | 5 | - | 0 | 0 | 0 | 5/5 | search 5 |
| follow_up | 7 | 4/6 | 2 | 0 | 0 | 1/1 | search 3, sql 4 |

## Better in B (1)

- **Q34** `layout` partial → **correct** (route `search`): How many customer complaints were closed in Q3 2026?

## Regressions on Q01–Q40 (0)

None: every regression-set question is as good as in A or better.

## Worse in B, new questions (0)

None.
