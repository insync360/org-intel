# Evaluation 2026-12-09-golden-manuals-router-on

17 questions (16 answerable, 1 unanswerable).  Access level `confidential`.  Judge: `nvidia/nemotron-3.5-super-vl-120b-a12b`.  Router: **on**.  Memory: **on**.  Cache: **on**.  Git `3b3d5d6`.

## Headline

| measure | value |
|---|---|
| Answer accuracy (judge: correct) | **8/16** (partial 2, wrong 1, judge errors 0) |
| Recall@5 | 1.00 |
| Precision@5 (share of the passages read that come from a right document) | 0.96 |
| MRR without → with reranker | 1.00 → 1.00 |
| Key facts present | 0.53 |
| Citation points to a right document | 11/11 |
| Faithful (every claim in the sources given) | **10/11** (partly 1, unfaithful 0, judge errors 0) |
| Latency per question p50 / p95 | 13.2 s / 65.5 s (answers from the cache: not real latency) |
| Correct declines (unanswerable said "not found") | 1/1 |
| False declines (answerable said "not found") | 5/16 |
| Routes used | search 17 |

## Scorecard per failure type

| failure type | n | recall@5 | MRR hybrid | MRR rerank | correct | partial | wrong | key facts | cites ok | false declines | correct declines | routes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| doc_says | 6 | 1.00 | 1.00 | 1.00 | 6/6 | 0 | 0 | 1.00 | 6/6 | 0/6 | - | search 6 |
| dense_spec | 3 | 1.00 | 1.00 | 1.00 | 0/3 | 1 | 0 | 0.22 | 1/1 | 2/3 | - | search 3 |
| chunk_cut | 4 | 1.00 | 1.00 | 1.00 | 1/4 | 1 | 0 | 0.19 | 2/2 | 2/4 | - | search 4 |
| table | 1 | 1.00 | 1.00 | 1.00 | 0/1 | 0 | 0 | 0.00 | - | 1/1 | - | search 1 |
| params | 1 | 1.00 | 1.00 | 1.00 | 0/1 | 0 | 1 | 0.00 | 1/1 | 0/1 | - | search 1 |
| code | 1 | 1.00 | 1.00 | 1.00 | 1/1 | 0 | 0 | 1.00 | 1/1 | 0/1 | - | search 1 |
| unanswerable | 1 | - | - | - | - | 0 | 0 | - | - | - | 1/1 | search 1 |

## Not right (8): the to-do list

- **M04** `dense_spec` **false_decline** (route `search`): What drive, motor, speeds and part limits does the HRT210SHS rotary table have?
  - expected: A Harmonic Drive gear set driven by a 3 HP AC servo motor; feed rates .001 to 270 deg./sec. with rapids to 360 deg./sec.; maximum part diameter 8.00" and weight 40 lb.
  - got: Not found in the documents.
  - why: declined (llm_not_found)
- **M06** `chunk_cut` **false_decline** (route `search`): In the ATP repeatability test, what is the maximum allowed difference between the recorded values, and what do you adjust if it is exceeded?
  - expected: If the highest and lowest recorded values differ by more than 0.002 (0.05 mm), measure and adjust the 3/8-24" x 2" setscrew in the ATP arm.
  - got: Not found in the documents.
  - why: declined (llm_not_found)
- **M08** `dense_spec` **false_decline** (route `search`): What can be used instead of a calibration ring to calibrate the WIPS work probe?
  - expected: A bored hole of known diameter in a fixture; any ring or bored hole works as long as the diameter is known.
  - got: Not found in the documents.
  - why: declined (llm_not_found)
- **M10** `chunk_cut` **false_decline** (route `search`): What do WIPS alarms 1082 and 1089 mean?
  - expected: 1082 Tool Out of Range (cutter size exceeds the maximum set in
  - got: Not found in the documents.
  - why: declined (llm_not_found)
- **M11** `table` **false_decline** (route `search`): What are the probable causes when the HRT display reads Indr dn?
  - expected: The platter is not fully up (HRT320FB only), which can be caused by low air pressure; check air pressure (60 psi minimum) and check platter clearance or excessive workpiece weight.
  - got: Not found in the documents.
  - why: declined (llm_not_found)
- **M14** `chunk_cut` **partial** (route `search`): What are the G105 arguments I, J, K, P and R?
  - expected: I initial push length (#3101), J part length plus cutoff (#3100), K minimum clamping length (#3102), P cutoff subprogram, R spindle orientation for a new bar.
  - got: I – Optional Initial Push Length; overrides macro variable #3101 (variable #3101 is used if I is not commanded) [1] J – Optional Part Length + Cutoff (macro variable …) [1] — the definition is cut off in the source. K, P, and R – not defined in the provided sources.
  - why: I and J match the reference, but J's macro variable #3100 is omitted, and the definitions for K (#3102 minimum clamping length), P (cutoff subprogram), and R (spindle orientation for a new bar) are missing.
- **M15** `params` **wrong** (route `search`): On the HRT RS-232 interface, which parameters must match the PC, and why must Parameter 12 be 3?
  - expected: Parameters 26 (RS-232 speed) and 33 (X-on/X-off) must match; Parameter 12 = 3 coordinates mill and controller motion and prevents the Aux. axis position mismatch alarm 355 in handle jog.
  - got: The RS-232 parameters that must match the PC are baud rate, parity, data bits, stop bits, flow control, and character coding [1]. Parameter 12 must be set to 3 because travel limits apply only to linear motion, which requires Parameter 12 to be 1, 2, 3, or 4 [3].
  - why: The answer lists generic RS-232 settings instead of Parameters 26 and 33, and gives an incorrect reason for Parameter 12 = 3 (travel limits/linear motion) rather than coordinating mill and controller motion to prevent Aux. axis position mismatch alarm 355 in handle jog.
- **M18** `dense_spec` **partial** (route `search`): What coupling does the HRT320FB use, how far does its platter lift, and what can it not be used with?
  - expected: A facegear (Hirth coupling); the platter lifts .070" during indexing; it cannot be used as a full fourth axis or with a tailstock.
  - got: The HRT320FB platter lifts .070” during positioning [1]. It cannot be used as a full fourth axis or with a tailstock [2], and it cannot be run directly from a mill [3]. The sources do not state what coupling the HRT320FB uses.
  - why: The platter lift (.070") and the restrictions (not a full fourth axis, not with a tailstock) are correct, but the coupling (facegear/Hirth coupling) is missing.

## Claims without a source (1)

- **M15** partly (route `search`): Parameter 12 must be set to 3 because travel limits apply only to linear motion
