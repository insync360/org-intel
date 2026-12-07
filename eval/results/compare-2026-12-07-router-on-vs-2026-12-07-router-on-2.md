# Comparison: `2026-12-07-router-on` (A) vs `2026-12-07-router-on-2` (B)

A: router **on**, git `8c5a3b4`.  B: router **on**, git `4739eb7`.  Same golden set: 54 vs 54 questions.

## Headline (A → B)

| measure | A → B |
|---|---|
| Correct | 35/48 |
| Partial | 10 |
| Wrong | 1 |
| False declines | 2 |
| Correct declines | 6/6 |
| Precision@k | - → **0.667** |
| Faithful | - → **45/46** |
| Latency p50 / p95 (s; cache on → on) | - → **0.4 / 1.2** |

## Per failure type (A → B)

| failure type | n | correct | partial | wrong | false declines | correct declines | routes in B |
|---|---|---|---|---|---|---|---|
| doc_says | 6 | 4/6 | 2 | 0 | 0 | - | search 6 |
| exact_id | 5 | 5/5 | 0 | 0 | 0 | - | search 5 |
| numbers | 8 | 8/8 | 0 | 0 | 0 | - | sql 8 |
| multi_hop | 4 | 2/4 | 1 | 1 | 0 | - | search 3, sql 1 |
| global_summary | 5 | 5/5 | 0 | 0 | 0 | - | search 1, sql 4 |
| negation | 6 | 5/6 | 1 | 0 | 0 | - | sql 6 |
| version | 4 | 2/4 | 2 | 0 | 0 | - | search 4 |
| visual | 2 | 0/2 | 0 | 0 | 2 | - | search 2 |
| layout | 2 | 1/2 | 1 | 0 | 0 | - | search 2 |
| unanswerable | 5 | - | 0 | 0 | 0 | 5/5 | search 5 |
| follow_up | 7 | 3/6 | 3 | 0 | 0 | 1/1 | search 4, sql 3 |

## Better in B (0)

None.

## Regressions on Q01–Q40 (0)

None: every regression-set question is as good as in A or better.

## Worse in B, new questions (0)

None.
