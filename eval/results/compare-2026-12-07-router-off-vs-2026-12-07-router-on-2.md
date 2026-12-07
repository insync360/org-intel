# Comparison: `2026-12-07-router-off` (A) vs `2026-12-07-router-on-2` (B)

A: router **off**, git `4739eb7`.  B: router **on**, git `4739eb7`.  Same golden set: 54 vs 54 questions.

## Headline (A → B)

| measure | A → B |
|---|---|
| Correct | 28/48 → **35/48** |
| Partial | 12 → **10** |
| Wrong | 3 → **1** |
| False declines | 5 → **2** |
| Correct declines | 6/6 |
| Precision@k | 0.667 |
| Faithful | 42/43 → **45/46** |
| Latency p50 / p95 (s; cache on → on) | 0.4 / 2.41 → **0.4 / 1.2** |

## Per failure type (A → B)

| failure type | n | correct | partial | wrong | false declines | correct declines | routes in B |
|---|---|---|---|---|---|---|---|
| doc_says | 6 | 4/6 | 2 | 0 | 0 | - | search 6 |
| exact_id | 5 | 5/5 | 0 | 0 | 0 | - | search 5 |
| numbers | 8 | 5/8 → **8/8** | 2 → **0** | 0 | 1 → **0** | - | sql 8 |
| multi_hop | 4 | 2/4 | 0 → **1** | 1 | 1 → **0** | - | search 3, sql 1 |
| global_summary | 5 | 4/5 → **5/5** | 1 → **0** | 0 | 0 | - | search 1, sql 4 |
| negation | 6 | 2/6 → **5/6** | 1 | 2 → **0** | 1 → **0** | - | sql 6 |
| version | 4 | 2/4 | 2 | 0 | 0 | - | search 4 |
| visual | 2 | 0/2 | 0 | 0 | 2 | - | search 2 |
| layout | 2 | 1/2 | 1 | 0 | 0 | - | search 2 |
| unanswerable | 5 | - | 0 | 0 | 0 | 5/5 | search 5 |
| follow_up | 7 | 3/6 | 3 | 0 | 0 | 1/1 | search 4, sql 3 |

## Better in B (9)

- **Q18** `multi_hop` false_decline → **partial** (route `sql`): Does the contract with the supplier of the VB-2207 valve bodies renew automatically?
- **Q24** `negation` wrong → **correct** (route `sql`): Which supplier contracts have no warranty clause?
- **Q25** `negation` wrong → **correct** (route `sql`): Which supplier contracts do not renew automatically?
- **Q26** `negation` false_decline → **correct** (route `sql`): Does the Lakeside Fasteners contract include a warranty?
- **Q41** `numbers` partial → **correct** (route `sql`): What was the total number of defects from January to June 2026?
- **Q42** `numbers` partial → **correct** (route `sql`): How many leak defects did BRAZE-02 produce in total from January to November 2026?
- **Q43** `numbers` false_decline → **correct** (route `sql`): Which machine recorded the most defects in total from January to November 2026?
- **Q44** `global_summary` partial → **correct** (route `sql`): How did gasket misalignment defects develop from January to November 2026?
- **Q46** `negation` partial → **correct** (route `sql`): Which supplier contracts do not give at least 24 months of warranty?

## Regressions on Q01–Q40 (1)

- **Q27** `negation` correct → **partial** (route `sql`): Which parts had no dimensional defects between July and November 2026?
  - got: HX-4412 and VB-2207 had no dimensional defects between July and November 2026. Both parts are documented in the QC reports for each month from QC-2026-07.pdf through QC-2026-11.pdf.; why: HX-4412 and VB-2207 are correctly identified as having no dimensional defects, but the answer omits the key fact that only HX-4421 had dimensional defects (from PRESS-03).

## Worse in B, new questions (0)

None.
