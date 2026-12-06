# Evaluation 2026-12-06-router-off

47 questions (42 answerable, 5 unanswerable).  Access level `confidential`.  Judge: `nvidia/nemotron-3.5-super-vl-120b-a12b`.  Router: **off**.  Git `c5258c6`.

## Headline

| measure | value |
|---|---|
| Answer accuracy (judge: correct) | **25/42** (partial 7, wrong 4, judge errors 1) |
| Recall@5 | 0.85 |
| MRR without → with reranker | 0.96 → 0.96 |
| Key facts present | 0.75 |
| Citation points to a right document | 35/37 |
| Correct declines (unanswerable said "not found") | 5/5 |
| False declines (answerable said "not found") | 5/42 |
| Routes used | search 47 |

## Scorecard per failure type

| failure type | n | recall@5 | MRR hybrid | MRR rerank | correct | partial | wrong | key facts | cites ok | false declines | correct declines | routes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| doc_says | 6 | 1.00 | 1.00 | 1.00 | 4/6 | 2 | 0 | 1.00 | 6/6 | 0/6 | - | search 6 |
| exact_id | 5 | 1.00 | 1.00 | 1.00 | 5/5 | 0 | 0 | 1.00 | 5/5 | 0/5 | - | search 5 |
| numbers | 8 | 0.84 | 1.00 | 1.00 | 5/8 | 0 | 2 | 0.62 | 7/7 | 1/8 | - | search 8 |
| multi_hop | 4 | 0.88 | 1.00 | 1.00 | 2/4 | 0 | 0 | 0.62 | 3/3 | 1/4 | - | search 4 |
| global_summary | 5 | 0.68 | 1.00 | 1.00 | 4/5 | 1 | 0 | 0.90 | 5/5 | 0/5 | - | search 5 |
| negation | 6 | 0.54 | 0.71 | 0.71 | 2/6 | 1 | 2 | 0.44 | 3/5 | 1/6 | - | search 6 |
| version | 4 | 1.00 | 1.00 | 1.00 | 2/4 | 2 | 0 | 1.00 | 4/4 | 0/4 | - | search 4 |
| visual | 2 | 1.00 | 1.00 | 1.00 | 0/2 | 0 | 0 | 0.00 | - | 2/2 | - | search 2 |
| layout | 2 | 1.00 | 1.00 | 1.00 | 1/2 | 1 | 0 | 1.00 | 2/2 | 0/2 | - | search 2 |
| unanswerable | 5 | - | - | - | - | 0 | 0 | - | - | - | 5/5 | search 5 |

## Not right (17): the to-do list

- **Q01** `doc_says` **partial** (route `search`): How often must torque wrenches be calibrated?
  - expected: Torque wrenches are calibrated every 6 months or 5,000 cycles, whichever comes first, with a tolerance of ±4%.
  - got: Torque wrenches must be calibrated every 6 months or 5,000 cycles, whichever comes first. [1]
  - why: The 6-month interval, 5,000-cycle limit, and whichever-comes-first rule are present, but the ±4% tolerance is missing.
- **Q03** `doc_says` **partial** (route `search`): What colour tag is used to mark nonconforming parts?
  - expected: A red tag; the parts go to the locked quarantine area within one shift.
  - got: Red tag [1]
  - why: The red tag is correct, but the locked quarantine area within one shift is missing.
- **Q18** `multi_hop` **false_decline** (route `search`): Does the contract with the supplier of the VB-2207 valve bodies renew automatically?
  - expected: No. The supplier is Ostrava Precision Castings s.r.o.; contract CTR-2025-021 has no renewal clause and ends on 2027-03-31.
  - got: Not found in the documents.
  - why: declined (llm_not_found)
- **Q20** `multi_hop` **error** (route `search`): Which machine had the most porosity defects in October 2026, and how must the rejected parts be marked?
  - expected: CNC-07 (14 porosity defects); rejected parts get a red tag per SOP-QA-003.
  - got: CNC-07 had the most porosity defects in October 2026, with 14 porosity defects on part VB-2207 [1]. The sources do not state how rejected parts must be marked.
  - why: unreadable judge reply: 
- **Q24** `negation` **wrong** (route `search`): Which supplier contracts have no warranty clause?
  - expected: Bharat Steel Plates Pvt. Ltd. and Lakeside Fasteners Inc..
  - got: None of the listed supplier contracts lack a warranty clause. All five sources contain a warranty section: - CTR-2026-018 Rev 1 (Deccan Safety Supplies Pvt. Ltd.) — Section 5 Warranty [1] - CTR-2026-022 Rev 1 (Great Lakes Forklift Parts Inc.) — Section 5 Warranty [2] - CTR-2025-014 Rev 1 (Nordseal G…
  - why: The reference states Bharat Steel Plates Pvt. Ltd. and Lakeside Fasteners Inc. have no warranty clause, but the assistant claims none lack a warranty clause and lists different suppliers, directly contradicting the reference.
- **Q25** `negation` **wrong** (route `search`): Which supplier contracts do not renew automatically?
  - expected: Ostrava Precision Castings s.r.o. and Lakeside Fasteners Inc..
  - got: None. All listed contracts renew automatically: CTR-2026-022 Rev 1 [1], CTR-2026-018 Rev 1 [2], CTR-2026-015 Rev 1 [3], CTR-2026-012 Rev 1 [4], CTR-2025-014 Rev 1 [5].
  - why: The assistant claims all listed contracts renew automatically, directly contradicting the reference, which states that Ostrava Precision Castings s.r.o. and Lakeside Fasteners Inc. do not renew automatically.
- **Q26** `negation` **false_decline** (route `search`): Does the Lakeside Fasteners contract include a warranty?
  - expected: No. Contract CTR-2026-009 has no warranty clause.
  - got: Not found in the documents.
  - why: declined (llm_not_found)
- **Q28** `version` **partial** (route `search`): What is the tie-bolt torque for HX-4421?
  - expected: 52 Nm (Rev B, effective 2026-09-15; Rev A said 45 Nm).
  - got: 52 Nm [1]
  - why: The 52 Nm value is correct, but the revision details (Rev B effective 2026-09-15; Rev A said 45 Nm) are missing.
- **Q31** `version` **partial** (route `search`): Why was the HX-4421 tie-bolt torque changed?
  - expected: Because of field reports of gasket weeping at 45 Nm under thermal cycling; it went from 45 to 52 Nm in Rev B.
  - got: The HX-4421 tie-bolt torque was raised from 45 Nm to 52 Nm because of field reports of gasket weeping at 45 Nm under thermal cycling. [1]
  - why: The 45 Nm to 52 Nm change and the cause (gasket weeping at 45 Nm under thermal cycling) are correct, but the Rev B revision detail from the reference is missing.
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
  - why: The action and owner match the reference, but the due date 2026-11-20 is missing.
- **Q41** `numbers` **wrong** (route `search`): What was the total number of defects from January to June 2026?
  - expected: 210 (32 + 34 + 39 + 30 + 40 + 35).
  - got: January: 32 [2]; February: 34 [5]; April: 30 [4]; May: 40 [3]; June: 35 [1]. Sum of available months: 171. March 2026 is not in the sources, so the full January–June total cannot be determined.
  - why: The reference states March had 39 defects and the January–June total was 210, but the assistant omits March, sums only 171, and says the full total cannot be determined, contradicting the reference.
- **Q42** `numbers` **wrong** (route `search`): How many leak defects did BRAZE-02 produce in total from January to November 2026?
  - expected: 54.
  - got: From the available sources, BRAZE-02 leak defects were: January 1 [3], July 3 [5], September 8 [4], October 12 [2], November 15 [1]. Total for these months: 39. Data for February, March, April, May, June, and August 2026 is missing.
  - why: The reference total is 54, but the assistant reports 39 for available months and states data is missing, contradicting the reference.
- **Q43** `numbers` **false_decline** (route `search`): Which machine recorded the most defects in total from January to November 2026?
  - expected: ASSY-1, with 122 defects.
  - got: Not found in the documents.
  - why: declined (llm_not_found)
- **Q44** `global_summary` **partial** (route `search`): How did gasket misalignment defects develop from January to November 2026?
  - expected: Stable at 13-16 per month from January to June, then they fell every month from 12 in July to 3 in November.
  - got: Gasket misalignment defects on HX-4421 (machine ASSY-1) decreased over the period: - January 2026: 15 [1] - April 2026: 13 [5] - July 2026: 12 [4] - September 2026: 6 [3] - November 2026: 3 [2] Overall, the count fell from 15 in January to 3 in November. The sources do not contain data for February,…
  - why: The cited values (15 in January, 13 in April, 12 in July, 6 in September, 3 in November) are consistent with the reference and nothing contradicts it, but the answer omits the key facts that defects were stable at 13-16 per month from January to June and that they fell every month from July to November, instead reporting only sampled months and noting missing data for the rest.
- **Q46** `negation` **partial** (route `search`): Which supplier contracts do not give at least 24 months of warranty?
  - expected: Ostrava Precision Castings s.r.o. (12 months); Bharat Steel Plates Pvt. Ltd. (no warranty clause); Lakeside Fasteners Inc. (no warranty clause); Elbe Packaging GmbH (6 months); Deccan Safety Supplies Pvt. Ltd. (12 months); Great Lakes Forklift Parts Inc. (18 months).
  - got: Great Lakes Forklift Parts Inc. (CTR-2026-022 Rev 1) — 18 months [1]; Deccan Safety Supplies Pvt. Ltd. (CTR-2026-018 Rev 1) — 12 months [2]; Ostrava Precision Castings s.r.o. (CTR-2025-021 Rev 1) — 12 months [3]; Elbe Packaging GmbH (CTR-2026-012 Rev 1) — 6 months [5]. Nordseal GmbH (CTR-2025-014 Re…
  - why: The listed suppliers and warranty periods are correct, but Bharat Steel Plates Pvt. Ltd. and Lakeside Fasteners Inc. (no warranty clause) are missing.
