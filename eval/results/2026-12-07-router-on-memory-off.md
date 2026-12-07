# Evaluation 2026-12-07-router-on-memory-off

54 questions (48 answerable, 6 unanswerable).  Access level `confidential`.  Judge: `nvidia/nemotron-3.5-super-vl-120b-a12b`.  Router: **on**.  Memory: **off**.  Git `8c5a3b4`.

## Headline

| measure | value |
|---|---|
| Answer accuracy (judge: correct) | **36/48** (partial 8, wrong 2, judge errors 0) |
| Recall@5 | 0.85 |
| MRR without → with reranker | 0.93 → 0.95 |
| Key facts present | 0.90 |
| Citation points to a right document | 45/46 |
| Correct declines (unanswerable said "not found") | 6/6 |
| False declines (answerable said "not found") | 2/48 |
| Routes used | search 33, sql 21 |
| Follow-ups read correctly (rewrite names what they refer to) | 2/7 |

## Scorecard per failure type

| failure type | n | recall@5 | MRR hybrid | MRR rerank | correct | partial | wrong | key facts | cites ok | false declines | correct declines | routes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| doc_says | 6 | 1.00 | 1.00 | 1.00 | 4/6 | 2 | 0 | 1.00 | 6/6 | 0/6 | - | search 6 |
| exact_id | 5 | 1.00 | 1.00 | 1.00 | 5/5 | 0 | 0 | 1.00 | 5/5 | 0/5 | - | search 5 |
| numbers | 8 | 0.84 | 1.00 | 1.00 | 8/8 | 0 | 0 | 1.00 | 8/8 | 0/8 | - | sql 8 |
| multi_hop | 4 | 0.88 | 1.00 | 1.00 | 2/4 | 1 | 1 | 0.75 | 4/4 | 0/4 | - | search 3, sql 1 |
| global_summary | 5 | 0.68 | 1.00 | 1.00 | 5/5 | 0 | 0 | 1.00 | 5/5 | 0/5 | - | search 1, sql 4 |
| negation | 6 | 0.54 | 0.70 | 0.71 | 5/6 | 1 | 0 | 1.00 | 6/6 | 0/6 | - | sql 6 |
| version | 4 | 1.00 | 1.00 | 1.00 | 2/4 | 2 | 0 | 1.00 | 4/4 | 0/4 | - | search 4 |
| visual | 2 | 1.00 | 1.00 | 1.00 | 0/2 | 0 | 0 | 0.00 | - | 2/2 | - | search 2 |
| layout | 2 | 1.00 | 1.00 | 1.00 | 1/2 | 1 | 0 | 1.00 | 2/2 | 0/2 | - | search 2 |
| unanswerable | 5 | - | - | - | - | 0 | 0 | - | - | - | 5/5 | search 5 |
| follow_up | 7 | 0.83 | 0.76 | 0.86 | 4/6 | 1 | 1 | 0.67 | 5/6 | 0/6 | 1/1 | search 5, sql 2 |

## Not right (12): the to-do list

- **Q01** `doc_says` **partial** (route `search`): How often must torque wrenches be calibrated?
  - expected: Torque wrenches are calibrated every 6 months or 5,000 cycles, whichever comes first, with a tolerance of ±4%.
  - got: Torque wrenches must be calibrated every 6 months or 5,000 cycles, whichever comes first. [1]
  - why: The 6-month interval, 5,000-cycle limit, and "whichever comes first" are correct, but the ±4% tolerance is missing.
- **Q03** `doc_says` **partial** (route `search`): What colour tag is used to mark nonconforming parts?
  - expected: A red tag; the parts go to the locked quarantine area within one shift.
  - got: Red tag [1]
  - why: The red tag is correct, but the detail about the locked quarantine area within one shift is missing.
- **Q18** `multi_hop` **partial** (route `sql`): Does the contract with the supplier of the VB-2207 valve bodies renew automatically?
  - expected: No. The supplier is Ostrava Precision Castings s.r.o.; contract CTR-2025-021 has no renewal clause and ends on 2027-03-31.
  - got: No. The contract with Ostrava Precision Castings s.r.o. for the VB-2207 valve bodies does not renew automatically, as it has no renewal clause (CTR-2025-021.pdf).
  - why: The answer correctly identifies the supplier, contract number, lack of renewal clause, and automatic renewal answer, but omits the key fact that the contract ends on 2027-03-31.
- **Q20** `multi_hop` **wrong** (route `search`): Which machine had the most porosity defects in October 2026, and how must the rejected parts be marked?
  - expected: CNC-07 (14 porosity defects); rejected parts get a red tag per SOP-QA-003.
  - got: CNC-07 had the most porosity defects in October 2026, with 14 porosity defects on part VB-2207 [1]. The sources do not state how rejected parts must be marked.
  - why: CNC-07 and 14 porosity defects are correct, but the answer claims the sources do not state how rejected parts must be marked, contradicting the reference that they get a red tag per SOP-QA-003.
- **Q27** `negation` **partial** (route `sql`): Which parts had no dimensional defects between July and November 2026?
  - expected: HX-4412 and VB-2207; only HX-4421 had dimensional defects (from PRESS-03).
  - got: HX-4412 and VB-2207 had no dimensional defects between July and November 2026. Both parts are documented in the QC reports for each month from QC-2026-07.pdf through QC-2026-11.pdf.
  - why: HX-4412 and VB-2207 are correctly identified as having no dimensional defects, but the answer omits the key fact that only HX-4421 had dimensional defects (from PRESS-03).
- **Q28** `version` **partial** (route `search`): What is the tie-bolt torque for HX-4421?
  - expected: 52 Nm (Rev B, effective 2026-09-15; Rev A said 45 Nm).
  - got: 52 Nm [1]
  - why: The torque value 52 Nm is correct, but the revision details (Rev B effective 2026-09-15; Rev A said 45 Nm) are missing.
- **Q31** `version` **partial** (route `search`): Why was the HX-4421 tie-bolt torque changed?
  - expected: Because of field reports of gasket weeping at 45 Nm under thermal cycling; it went from 45 to 52 Nm in Rev B.
  - got: The HX-4421 tie-bolt torque was raised from 45 Nm to 52 Nm because of field reports of gasket weeping at 45 Nm under thermal cycling. [1]
  - why: The gasket-weeping cause and the 45 Nm to 52 Nm change match the reference, but the Rev B detail is missing; nothing contradicts the reference.
- **Q32** `visual` **false_decline** (route `search`): What was the first-pass yield of Line 2 in September 2026?
  - expected: 93.8%.
  - got: Not found in the documents.
  - why: declined (llm_not_found)
- **Q33** `visual` **false_decline** (route `search`): What was the scrap cost for HX-4412 in November 2026?
  - expected: 4850 EUR (the highest of the three parts).
  - got: Not found in the documents.
  - why: declined (llm_not_found)
- **Q35** `layout` **partial** (route `search`): What corrective action was assigned for the BRAZE-02 leaks in October 2026, and who owns it?
  - expected: Replace the furnace vacuum door seal; owner M. Iyer, due 2026-11-20.
  - got: Action: replace the furnace vacuum door seal. Owner: M. Iyer. [1]
  - why: The action and owner match, but the due date 2026-11-20 is missing.
- **Q52** `follow_up` **wrong** (route `search`, fallback sql:no_sql): Which of those two renews automatically?
  - expected: Bharat Steel Plates Pvt. Ltd. (CTR-2026-003); the Lakeside Fasteners contract has no renewal clause.
  - got: All five supply agreements renew automatically for further periods of 12 months unless written notice is given before the end of the current term: Elbe Packaging GmbH requires 30 days’ notice [1], Great Lakes Forklift Parts Inc. requires 60 days’ notice [2], Nordseal GmbH requires 90 days’ notice [3…
  - why: It does not answer which of the two renews automatically; it discusses five other agreements and omits both key facts (Bharat Steel Plates renews automatically; Lakeside Fasteners has no renewal clause).
- **Q54** `follow_up` **partial** (route `search`): How often must torque wrenches be calibrated?
  - expected: Torque wrenches are calibrated every 6 months or 5,000 cycles, whichever comes first, with a tolerance of ±4%.
  - got: Torque wrenches must be calibrated every 6 months or 5,000 cycles, whichever comes first. [1]
  - why: The 6-month interval, 5,000-cycle limit, and whichever-comes-first rule are correct, but the ±4% tolerance is missing.
