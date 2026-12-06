# Comparison: `2026-12-06-router-off-2` (A) vs `2026-12-06-router-on-2` (B)

A: router **off**, git `c5258c6`.  B: router **on**, git `c5258c6`.  Same golden set: 47 vs 47 questions.

## Headline (A → B)

| measure | A → B |
|---|---|
| Correct | 25/42 → **30/42** |
| Partial | 9 → **6** |
| Wrong | 3 → **2** |
| False declines | 5 → **3** |
| Correct declines | 5/5 |

## Per failure type (A → B)

| failure type | n | correct | partial | wrong | false declines | correct declines | routes in B |
|---|---|---|---|---|---|---|---|
| doc_says | 6 | 4/6 | 2 | 0 | 0 | - | search 6 |
| exact_id | 5 | 5/5 | 0 | 0 | 0 | - | search 5 |
| numbers | 8 | 5/8 → **7/8** | 2 → **1** | 0 | 1 → **0** | - | sql 8 |
| multi_hop | 4 | 2/4 | 0 | 1 | 1 | - | search 4 |
| global_summary | 5 | 4/5 → **3/5** | 1 → **0** | 0 → **1** | 0 | - | sql 4, summary 1 |
| negation | 6 | 2/6 → **6/6** | 1 → **0** | 2 → **0** | 1 → **0** | - | search 1, sql 5 |
| version | 4 | 2/4 | 2 | 0 | 0 | - | search 4 |
| visual | 2 | 0/2 | 0 | 0 | 2 | - | search 2 |
| layout | 2 | 1/2 | 1 | 0 | 0 | - | search 2 |
| unanswerable | 5 | - | 0 | 0 | 0 | 5/5 | search 5 |

## Better in B (6)

- **Q24** `negation` wrong → **correct** (route `sql`): Which supplier contracts have no warranty clause?
- **Q25** `negation` wrong → **correct** (route `sql`): Which supplier contracts do not renew automatically?
- **Q26** `negation` false_decline → **correct** (route `sql`): Does the Lakeside Fasteners contract include a warranty?
- **Q42** `numbers` partial → **correct** (route `sql`): How many leak defects did BRAZE-02 produce in total from January to November 2026?
- **Q43** `numbers` false_decline → **correct** (route `sql`): Which machine recorded the most defects in total from January to November 2026?
- **Q46** `negation` partial → **correct** (route `sql`): Which supplier contracts do not give at least 24 months of warranty?

## Regressions on Q01–Q40 (1)

- **Q22** `global_summary` correct → **error** (route `summary`): What were the main quality issues in Q3 2026?
  - got: Main Q3 2026 quality issues (per Quality Bulletin QB-2026-Q3 Rev 1): - HX-4421 gasket misalignment at ASSY-1: fell from 12 in July to 6 in September after SOP-QA-001 Rev 2 added a hardness check at go; why: unreadable judge reply: 

## Worse in B, new questions (1)

- **Q44** `global_summary` partial → **wrong** (route `sql`): How did gasket misalignment defects develop from January to November 2026?
  - got: Gasket misalignment defects started at 15 in January 2026, fluctuated between 12 and 16 through June 2026, then declined steadily to 12 in July, 10 in August, 6 in September, 4 in October, and 3 in No; why: The assistant states defects fluctuated between 12 and 16 from January to June, implying a low of 12, which contradicts the reference's stable range of 13–16.
