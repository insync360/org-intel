# Comparison: `2026-12-07-router-on-memory-off` (A) vs `2026-12-07-router-on` (B)

A: router **on**, git `8c5a3b4`.  B: router **on**, git `8c5a3b4`.  Same golden set: 54 vs 54 questions.

## Headline (A → B)

| measure | A → B |
|---|---|
| Correct | 36/48 → **35/48** |
| Partial | 8 → **10** |
| Wrong | 2 → **1** |
| False declines | 2 |
| Correct declines | 6/6 |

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
| follow_up | 7 | 4/6 → **3/6** | 1 → **3** | 1 → **0** | 0 | 1/1 | search 4, sql 3 |

## Better in B (1)

- **Q52** `follow_up` wrong → **correct** (route `sql`): Which of those two renews automatically?

## Regressions on Q01–Q40 (0)

None: every regression-set question is as good as in A or better.

## Worse in B, new questions (2)

- **Q49** `follow_up` correct → **partial** (route `search`): Why was it changed?
  - got: The tie-bolt torque for HX-4421 was raised from 45 Nm to 52 Nm because of field reports of gasket weeping at 45 Nm under thermal cycling. [1]; why: The reason (gasket weeping at 45 Nm under thermal cycling) and the 45 to 52 Nm change are correct, but the answer omits that the change was made in Rev B.
- **Q51** `follow_up` correct → **partial** (route `sql`): Does their contract renew automatically?
  - got: Yes, the Nordseal GmbH contract for EPDM gaskets GK-118 includes a renewal clause, as documented in CTR-2025-014.pdf.; why: The answer confirms automatic renewal and the correct contract number, but omits the key facts that renewal is for 12 months and requires 90 days' written notice to opt out.
