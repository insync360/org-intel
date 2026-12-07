# Comparison: `2026-12-06-router-on-3` (A) vs `2026-12-07-router-on` (B)

A: router **on**, git `76139f8`.  B: router **on**, git `8c5a3b4`.  Same golden set: 47 vs 54 questions.

## Headline (A → B)

| measure | A → B |
|---|---|
| Correct | 32/42 → **35/48** |
| Partial | 7 → **10** |
| Wrong | 1 |
| False declines | 2 |
| Correct declines | 5/5 → **6/6** |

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

## Better in B (0)

None.

## Regressions on Q01–Q40 (0)

None: every regression-set question is as good as in A or better.

## Worse in B, new questions (0)

None.
