"""The golden question set. Answers are built from facts.py, so they always match the documents.

Fields per question:
  question, answer        what a user asks, and the correct answer
  must_contain            short facts a correct answer must include (checked against the PDFs in tests)
  source_docs             files that contain the answer
  failure_type            which weakness the question probes (see docs/architecture.md)
  answerable              False = the documents do not contain the answer; the system should decline
  absent_terms            (unanswerable only) terms that appear in no document
  aggregate               (Q41+, M6) the answer combines MORE documents than the LLM reads (top_n): totals over
                          many monthly reports, or a check across all contracts. Computed numbers in must_contain
                          appear in no single document.
  history                 (Q48+, M8) the earlier turn(s) of the conversation, [{question, answer}]. The question is
                          a follow-up that only makes sense with them ("When does the Lakeside one end?").
  read_as                 (follow-ups) words the standalone question must contain once rewritten: proof the
                          follow-up was understood ("Lakeside"), independent of how complete the answer is.
"""

from org_intel.synthetic import facts as F

FAILURE_TYPES = ["doc_says", "exact_id", "numbers", "multi_hop", "global_summary",
                 "negation", "version", "visual", "layout", "unanswerable", "follow_up"]


def _q(failure_type: str, question: str, answer: str, must_contain: list[str], source_docs: list[str]) -> dict:
    return {"question": question, "answer": answer, "must_contain": must_contain,
            "source_docs": source_docs, "failure_type": failure_type, "answerable": True}


def _aggregate(failure_type: str, question: str, answer: str, must_contain: list[str], source_docs: list[str]) -> dict:
    return {**_q(failure_type, question, answer, must_contain, source_docs), "aggregate": True}


def _unanswerable(question: str, absent_terms: list[str]) -> dict:
    return {"question": question, "answer": "Not found in the documents.", "must_contain": [],
            "source_docs": [], "failure_type": "unanswerable", "answerable": False,
            "absent_terms": absent_terms}


def _questions() -> list[dict]:
    a, b = F.HX4421_REV_A, F.HX4421_REV_B
    g = F.GASKET_GK118
    leak = F.defect_series("BRAZE-02", "leak")
    gasket = F.defect_series("ASSY-1", "gasket misalignment")
    by_total = {m: F.month_total(m) for m in F.MONTHS}
    worst_month = max(by_total, key=by_total.get)
    no_warranty = [c for c in F.CONTRACTS if c.warranty_months is None]
    no_renewal = [c for c in F.CONTRACTS if not c.renewal_clause]
    nordseal = next(c for c in F.CONTRACTS if c.supplier == g["supplier"])
    ostrava = next(c for c in F.CONTRACTS if c.supplier.startswith("Ostrava"))
    lakeside = next(c for c in F.CONTRACTS if c.supplier.startswith("Lakeside"))
    ca10 = F.CORRECTIVE_ACTIONS["2026-10"]
    all_qc = [f"QC-{m}.pdf" for m in F.MONTHS]

    return [
        # --- doc_says: the answer is stated plainly in one document ---
        _q("doc_says", "How often must torque wrenches be calibrated?",
           f"Torque wrenches are calibrated {F.CALIBRATION_INTERVAL}, with a tolerance of {F.CALIBRATION_TOLERANCE}.",
           ["6 months", "5,000 cycles"], ["SOP-QA-004.pdf"]),
        _q("doc_says", "Who can approve a use-as-is disposition for nonconforming material?",
           f"The Material Review Board, made up of {F.MRB_MEMBERS}.",
           ["Material Review Board", "Quality Manager", "Engineering Lead"], ["SOP-QA-003.pdf"]),
        _q("doc_says", "What colour tag is used to mark nonconforming parts?",
           f"A {F.QUARANTINE_TAG} tag; the parts go to the locked quarantine area within one shift.",
           [F.QUARANTINE_TAG], ["SOP-QA-003.pdf"]),
        _q("doc_says", "How long must torque verification records be kept?",
           f"{F.TORQUE_RECORD_RETENTION_YEARS} years from the date of shipment.",
           [f"{F.TORQUE_RECORD_RETENTION_YEARS} years"], ["SOP-QA-002.pdf"]),
        _q("doc_says", "Which leak test is used at final inspection on Assembly Line 2?",
           f"A {F.LINE2_LEAK_TEST} (Line 1 uses a hydrostatic test instead).",
           ["helium leak test"], ["SOP-QA-005A.pdf"]),
        _q("doc_says", "What pressure and duration are used for the leak test at final inspection on Line 1?",
           f"A {F.LINE1_LEAK_TEST}.", ["10 bar", "5 minutes"], ["SOP-QA-005.pdf"]),

        # --- exact_id: look-alike part codes must not be confused ---
        _q("exact_id", "What material are the plates of HX-4412 made of?",
           f"{F.HX4412.material.capitalize()} (not SS316L, which is HX-4421).", ["SS304"], ["SPEC-HX-4412.pdf"]),
        _q("exact_id", "What is the torque for the mounting studs on HX-4412?",
           f"{F.HX4412.torque_nm} Nm.", [f"{F.HX4412.torque_nm} Nm"], ["SPEC-HX-4412.pdf"]),
        _q("exact_id", "What hardness must gasket GK-118 have?", f"{g['hardness']}.", ["70 ±5 Shore A"],
           ["SPEC-GK-118.pdf"]),
        _q("exact_id", "What is the seat leak test for VB-2207?",
           f"{F.VB2207_LEAK_TEST['pressure_bar']} bar air for {F.VB2207_LEAK_TEST['duration_s']} seconds, "
           f"{F.VB2207_LEAK_TEST['criterion']}.", ["6 bar", "60 seconds"], ["SPEC-VB-2207.pdf"]),
        _q("exact_id", "Which furnace is used to braze HX-4412?", f"{F.HX4412.process_machine}.",
           [F.HX4412.process_machine], ["SPEC-HX-4412.pdf"]),

        # --- numbers: values from tables ---
        _q("numbers", "How many porosity defects were recorded on CNC-07 in October 2026?",
           f"{F.defect_series('CNC-07', 'porosity')[3]}.", [str(F.defect_series("CNC-07", "porosity")[3])],
           ["QC-2026-10.pdf"]),
        _q("numbers", "What was the total number of defects in August 2026?",
           f"{by_total['2026-08']}.", [str(by_total["2026-08"])], ["QC-2026-08.pdf"]),
        _q("numbers", "How many gasket misalignment defects were there in September 2026?",
           f"{gasket[2]}.", [str(gasket[2])], ["QC-2026-09.pdf"]),
        _q("numbers", "How many leak defects did BRAZE-02 produce in total from July to November 2026?",
           f"{sum(leak)} ({' + '.join(map(str, leak))}).", [str(x) for x in leak], all_qc),
        _q("numbers", "Which month between July and November 2026 had the most defects?",
           f"{F.MONTH_NAMES[worst_month]}, with {by_total[worst_month]} defects.", [str(by_total[worst_month])],
           all_qc),

        # --- multi_hop: needs two or more documents ---
        _q("multi_hop", "Who supplies the gasket used on HX-4421, and how long is their warranty?",
           f"{g['supplier']} supplies gasket {F.HX4421_GASKET}; the warranty is {nordseal.warranty_months} months.",
           [F.HX4421_GASKET, g["supplier"], f"{nordseal.warranty_months} months"],
           ["SPEC-HX-4421_RevB.pdf", "SPEC-GK-118.pdf", f"{nordseal.file_no}.pdf"]),
        _q("multi_hop", "Does the contract with the supplier of the VB-2207 valve bodies renew automatically?",
           f"No. The supplier is {ostrava.supplier}; contract {ostrava.file_no} has no renewal clause and ends on {ostrava.end}.",
           [ostrava.supplier, ostrava.end], ["SPEC-VB-2207.pdf", f"{ostrava.file_no}.pdf"]),
        _q("multi_hop", "To what torque should the tie-bolts from Lakeside Fasteners be tightened?",
           f"{b.torque_nm} Nm: Lakeside supplies {F.HX4421_TIE_BOLT} tie-bolts for HX-4421, and the current spec (Rev B) "
           f"requires {b.torque_nm} Nm.", [F.HX4421_TIE_BOLT, f"{b.torque_nm} Nm"],
           [f"{lakeside.file_no}.pdf", "SPEC-HX-4421_RevB.pdf"]),
        _q("multi_hop", "Which machine had the most porosity defects in October 2026, and how must the rejected parts be marked?",
           f"CNC-07 ({F.defect_series('CNC-07', 'porosity')[3]} porosity defects); rejected parts get a "
           f"{F.QUARANTINE_TAG} tag per SOP-QA-003.", ["CNC-07", F.QUARANTINE_TAG],
           ["QC-2026-10.pdf", "SOP-QA-003.pdf"]),

        # --- global_summary: themes across many documents ---
        _q("global_summary", "What is the trend in leak defects on BRAZE-02 from July to November 2026?",
           f"Rising every month: {', '.join(map(str, leak))}.", [str(leak[0]), str(leak[-1])], all_qc),
        _q("global_summary", "What were the main quality issues in Q3 2026?",
           "Gasket misalignment on HX-4421 fell after SOP-QA-001 Rev 2; brazing leaks on BRAZE-02 increased every "
           "month; porosity on VB-2207 bodies from CNC-07 stayed high.",
           ["BRAZE-02", "CNC-07", "gasket misalignment"], ["QB-2026-Q3.pdf"]),
        _q("global_summary", "How did gasket misalignment defects change from July to November 2026?",
           f"They fell steadily from {gasket[0]} to {gasket[-1]}.", [str(gasket[0]), str(gasket[-1])], all_qc),

        # --- negation: the answer is about what is missing ---
        _q("negation", "Which supplier contracts have no warranty clause?",
           " and ".join(c.supplier for c in no_warranty) + ".", [c.supplier for c in no_warranty],
           [f"{c.file_no}.pdf" for c in no_warranty]),
        _q("negation", "Which supplier contracts do not renew automatically?",
           " and ".join(c.supplier for c in no_renewal) + ".", [c.supplier for c in no_renewal],
           [f"{c.file_no}.pdf" for c in no_renewal]),
        _q("negation", "Does the Lakeside Fasteners contract include a warranty?",
           f"No. Contract {lakeside.file_no} has no warranty clause.", [lakeside.file_no],
           [f"{lakeside.file_no}.pdf"]),
        _q("negation", "Which parts had no dimensional defects between July and November 2026?",
           "HX-4412 and VB-2207; only HX-4421 had dimensional defects (from PRESS-03).", ["HX-4412", "VB-2207"],
           all_qc),

        # --- version: only the latest revision is right ---
        _q("version", "What is the tie-bolt torque for HX-4421?",
           f"{b.torque_nm} Nm (Rev B, effective {F.HX4421_REV_B_DATE}; Rev A said {a.torque_nm} Nm).",
           [f"{b.torque_nm} Nm"], ["SPEC-HX-4421_RevB.pdf"]),
        _q("version", "What sample size is used for incoming inspection?",
           f"{F.SOP001_REV2['sample_size']} pieces per lot (SOP-QA-001 Rev 2; Rev 1 used {F.SOP001_REV1['sample_size']}).",
           [str(F.SOP001_REV2["sample_size"])], ["SOP-QA-001_Rev2.pdf"]),
        _q("version", "What changed between Rev 1 and Rev 2 of the incoming inspection SOP?",
           f"Sample size went from {F.SOP001_REV1['sample_size']} to {F.SOP001_REV2['sample_size']} pieces per lot, "
           "and a gasket hardness check was added.", [str(F.SOP001_REV2["sample_size"]), "hardness"],
           ["SOP-QA-001_Rev2.pdf"]),
        _q("version", "Why was the HX-4421 tie-bolt torque changed?",
           f"Because of {F.HX4421_REV_B_REASON}; it went from {a.torque_nm} to {b.torque_nm} Nm in Rev B.",
           ["gasket weeping"], ["SPEC-HX-4421_RevB.pdf"]),

        # --- visual: the answer is only in a chart image ---
        _q("visual", "What was the first-pass yield of Line 2 in September 2026?",
           f"{F.FIRST_PASS_YIELD_SEP['Line 2']}%.", [str(F.FIRST_PASS_YIELD_SEP["Line 2"])], ["QC-2026-09.pdf"]),
        _q("visual", "What was the scrap cost for HX-4412 in November 2026?",
           f"{F.SCRAP_COST_NOV_EUR['HX-4412']} EUR (the highest of the three parts).",
           [str(F.SCRAP_COST_NOV_EUR["HX-4412"])], ["QC-2026-11.pdf"]),

        # --- layout: the answer is in the right-hand column of a two-column page ---
        _q("layout", "How many customer complaints were closed in Q3 2026?",
           f"{F.Q3_COMPLAINTS_CLOSED} (of {F.Q3_COMPLAINTS_OPENED} opened).", [str(F.Q3_COMPLAINTS_CLOSED)],
           ["QB-2026-Q3.pdf"]),
        _q("layout", "What corrective action was assigned for the BRAZE-02 leaks in October 2026, and who owns it?",
           f"{ca10[1].capitalize()}; owner {ca10[2]}, due {ca10[3]}.", ["vacuum door seal", ca10[2]],
           ["QC-2026-10.pdf"]),

        # --- unanswerable: plausible but not in the documents ---
        _unanswerable("What is the tie-bolt torque for HX-4471?", ["HX-4471"]),
        _unanswerable("What warranty period is in our contract with Rheinmetall?", ["Rheinmetall"]),
        _unanswerable("How many defects were recorded in December 2026?", ["December"]),
        _unanswerable("How often must the coordinate measuring machine (CMM) be calibrated?", ["CMM", "coordinate measuring"]),
        _unanswerable("How many defects did welding station WELD-05 produce in October 2026?", ["WELD-05"]),
    ]


def _aggregate_questions() -> list[dict]:
    """M6 (Q41+): questions that need more source documents than top_n. Q01-Q40 are never changed."""
    h1 = F.ALL_MONTHS[:6]
    h1_files = [f"QC-{m}.pdf" for m in h1]
    all_files = [f"QC-{m}.pdf" for m in F.ALL_MONTHS]
    contract_files = [f"{c.file_no}.pdf" for c in F.CONTRACTS]

    h1_total = sum(F.month_total(m) for m in h1)
    leak_all = F.defect_series("BRAZE-02", "leak", F.ALL_MONTHS)
    machines = sorted({m for m, _, _ in F.DEFECTS})
    machine_totals = {m: F.machine_total(m, F.ALL_MONTHS) for m in machines}
    top_machine = max(machine_totals, key=machine_totals.get)
    gasket_all = F.defect_series("ASSY-1", "gasket misalignment", F.ALL_MONTHS)
    totals = {m: F.month_total(m) for m in F.ALL_MONTHS}
    high, low = max(totals, key=totals.get), min(totals, key=totals.get)
    short_warranty = [c for c in F.CONTRACTS if c.warranty_months is None or c.warranty_months < 24]
    short_notice = [c for c in F.CONTRACTS if c.renewal_clause and c.notice_days != 90]

    return [
        _aggregate("numbers", "What was the total number of defects from January to June 2026?",
                   f"{h1_total} ({' + '.join(str(totals[m]) for m in h1)}).", [str(h1_total)], h1_files),
        _aggregate("numbers", "How many leak defects did BRAZE-02 produce in total from January to November 2026?",
                   f"{sum(leak_all)}.", [str(sum(leak_all))], all_files),
        _aggregate("numbers", "Which machine recorded the most defects in total from January to November 2026?",
                   f"{top_machine}, with {machine_totals[top_machine]} defects.",
                   [top_machine, str(machine_totals[top_machine])], all_files),
        _aggregate("global_summary", "How did gasket misalignment defects develop from January to November 2026?",
                   f"Stable at {min(gasket_all[:6])}-{max(gasket_all[:6])} per month from January to June, then they fell "
                   f"every month from {gasket_all[6]} in July to {gasket_all[-1]} in November.",
                   [str(max(gasket_all[:6])), str(gasket_all[-1])], all_files),
        _aggregate("global_summary", "Which months from January to November 2026 had the most and the fewest defects?",
                   f"Most: {F.MONTH_NAMES[high]} ({totals[high]}); fewest: {F.MONTH_NAMES[low]} ({totals[low]}).",
                   [str(totals[high]), str(totals[low])], all_files),
        _aggregate("negation", "Which supplier contracts do not give at least 24 months of warranty?",
                   "; ".join(f"{c.supplier} ({f'{c.warranty_months} months' if c.warranty_months else 'no warranty clause'})"
                             for c in short_warranty) + ".",
                   [c.supplier for c in short_warranty], contract_files),
        _aggregate("negation", "Which supplier contracts renew automatically but do not require 90 days' notice?",
                   "; ".join(f"{c.supplier} ({c.notice_days} days)" for c in short_notice) + ".",
                   [c.supplier for c in short_notice], contract_files),
    ]


def _follow_up(question: str, answer: str, must_contain: list[str], source_docs: list[str],
               history: list[tuple[str, str]], read_as: list[str]) -> dict:
    return {**_q("follow_up", question, answer, must_contain, source_docs),
            "history": [{"question": q, "answer": a} for q, a in history], "read_as": read_as}


def _follow_up_unanswerable(question: str, absent_terms: list[str], history: list[tuple[str, str]],
                            read_as: list[str]) -> dict:
    return {**_unanswerable(question, absent_terms), "failure_type": "follow_up",
            "history": [{"question": q, "answer": a} for q, a in history], "read_as": read_as}


def _follow_up_questions() -> list[dict]:
    """M8 (Q48+): follow-ups that only make sense with the earlier turn. Earlier answers come from the fact sheet,
    so a follow-up is scored on its own, not on how well the system answered the first question."""
    lakeside = next(c for c in F.CONTRACTS if c.supplier.startswith("Lakeside"))
    nordseal = next(c for c in F.CONTRACTS if c.supplier == F.GASKET_GK118["supplier"])
    bharat = next(c for c in F.CONTRACTS if c.supplier.startswith("Bharat"))
    no_warranty = [c for c in F.CONTRACTS if c.warranty_months is None]
    a, b = F.HX4421_REV_A, F.HX4421_REV_B
    leak = dict(zip(F.ALL_MONTHS, F.defect_series("BRAZE-02", "leak", F.ALL_MONTHS)))
    expiring = [c for c in F.CONTRACTS if c.end.startswith("2027")]

    return [
        _follow_up("When does the Lakeside one end?",
                   f"The Lakeside Fasteners contract ({lakeside.file_no}) ends on {lakeside.end}.",
                   [lakeside.end], [f"{lakeside.file_no}.pdf"],
                   [("Which supplier contracts expire in 2027?",
                     "; ".join(f"{c.supplier} ({c.end})" for c in expiring) + ".")], ["Lakeside"]),
        _follow_up("Why was it changed?",
                   f"Because of {F.HX4421_REV_B_REASON}; Rev B raised it from {a.torque_nm} to {b.torque_nm} Nm.",
                   ["gasket weeping"], ["SPEC-HX-4421_RevB.pdf"],
                   [("What is the tie-bolt torque for HX-4421?", f"{b.torque_nm} Nm (Rev B).")], ["HX-4421", "torque"]),
        _follow_up("And in November?",
                   f"{leak['2026-11']} leak defects on BRAZE-02 in November 2026.",
                   [str(leak["2026-11"])], ["QC-2026-11.pdf"],
                   [("How many leak defects did BRAZE-02 have in October 2026?", f"{leak['2026-10']}.")],
                   ["BRAZE-02", "leak", "November"]),
        _follow_up("Does their contract renew automatically?",
                   f"Yes. Contract {nordseal.file_no} renews automatically for 12 months unless either party gives "
                   f"{nordseal.notice_days} days' written notice.",
                   [f"{nordseal.notice_days} days"], [f"{nordseal.file_no}.pdf"],
                   [("Who supplies gasket GK-118?", f"{nordseal.supplier}.")], ["Nordseal"]),
        _follow_up("Which of those two renews automatically?",
                   f"{bharat.supplier} ({bharat.file_no}); the Lakeside Fasteners contract has no renewal clause.",
                   ["Bharat Steel Plates"], [f"{c.file_no}.pdf" for c in no_warranty],
                   [("Which supplier contracts have no warranty clause?",
                     " and ".join(c.supplier for c in no_warranty) + ".")], ["Bharat", "Lakeside"]),
        _follow_up_unanswerable("And for HX-4471?", ["HX-4471"],
                                [("What is the torque for the mounting studs on HX-4412?",
                                  f"{F.HX4412.torque_nm} Nm.")], ["HX-4471", "torque"]),
        _follow_up("How often must torque wrenches be calibrated?",
                   f"Torque wrenches are calibrated {F.CALIBRATION_INTERVAL}, with a tolerance of {F.CALIBRATION_TOLERANCE}.",
                   ["6 months", "5,000 cycles"], ["SOP-QA-004.pdf"],
                   [("How many leak defects did BRAZE-02 have in October 2026?", f"{leak['2026-10']}.")],
                   ["torque wrenches"]),  # a topic switch: stays about torque wrenches
    ]


def golden_set() -> list[dict]:
    questions = _questions() + _aggregate_questions() + _follow_up_questions()
    for i, q in enumerate(questions, 1):
        q["id"] = f"Q{i:02d}"
    return [{"id": q.pop("id"), **q} for q in questions]
