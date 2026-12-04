"""Document templates. Each function turns facts into a DocSpec (content blocks + true metadata).

The text is written by hand (not by an LLM) so we control exactly where each fact appears.
"""

from dataclasses import dataclass, field

from org_intel.synthetic import facts as F

# ---------- content blocks ----------


@dataclass(frozen=True)
class H:  # heading
    text: str


@dataclass(frozen=True)
class P:  # paragraph
    text: str


@dataclass(frozen=True)
class Bullets:
    items: list[str]


@dataclass(frozen=True)
class Table:
    header: list[str]
    rows: list[list[str]]


@dataclass(frozen=True)
class Chart:  # rendered as an IMAGE: its numbers are not extractable text
    title: str
    labels: list[str]
    values: list[float]
    unit: str


@dataclass(frozen=True)
class ColumnBreak:  # in two-column documents: continue in the right column
    pass


Block = H | P | Bullets | Table | Chart | ColumnBreak


@dataclass
class DocSpec:
    filename: str
    doc_no: str
    title: str
    doc_type: str  # sop | spec | qc_report | contract | default
    revision: str
    date: str
    blocks: list[Block]
    is_latest: bool = True
    supersedes: str | None = None
    access_level: str = "internal"  # internal | confidential
    columns: int = 1
    department: str = F.DEPARTMENT
    meta_extra: dict = field(default_factory=dict)

    def manifest_entry(self) -> dict:
        return {
            "file": self.filename,
            "doc_no": self.doc_no,
            "title": self.title,
            "doc_type": self.doc_type,
            "department": self.department,
            "version": self.revision,
            "date": self.date,
            "is_latest": self.is_latest,
            "supersedes": self.supersedes,
            "access_level": self.access_level,
            "columns": self.columns,
        }


def _approval(prepared: str, approved: str) -> list[Block]:
    return [H("Approval"), Table(["Role", "Name"], [["Prepared by", prepared], ["Approved by", approved]])]


# ---------- SOPs ----------


def sop_incoming(rev: dict) -> DocSpec:
    steps = [
        "Check the delivery note against the purchase order: part code, quantity and lot number.",
        f"Draw a random sample of {rev['sample_size']} pieces per lot (AQL {F.SOP001_AQL}, general inspection level II).",
        "Inspect the sample visually for cracks, cuts, flash and contamination.",
        "Measure critical dimensions listed in the part specification with calibrated gauges.",
    ]
    if rev["hardness_check"]:
        steps.append(f"For gaskets, measure hardness on 5 pieces per lot; accept only if within {F.GASKET_GK118['hardness']}.")
    steps.append("Record results in the incoming inspection log and release or quarantine the lot.")
    blocks: list[Block] = [
        H("1. Purpose"),
        P("This procedure defines how purchased components and raw materials are inspected on arrival "
          "before they are released to production."),
        H("2. Scope"),
        P("Applies to all purchased gaskets, plates, fasteners and castings received at Plant 2 goods-in."),
        H("3. Procedure"),
        Bullets([f"Step {i}: {s}" for i, s in enumerate(steps, 1)]),
        H("4. Nonconforming lots"),
        P("Lots that fail inspection are handled according to SOP-QA-003 Control of Nonconforming Material."),
    ]
    if rev["rev"] == "2":
        blocks += [H("5. Revision history"),
                   Table(["Rev", "Date", "Change"],
                         [["1", F.SOP001_REV1["date"], "First issue"],
                          ["2", F.SOP001_REV2["date"],
                           f"Sample size increased from {F.SOP001_REV1['sample_size']} to {F.SOP001_REV2['sample_size']} "
                           "pieces per lot; gasket hardness check added"]])]
    return DocSpec(
        filename=f"SOP-QA-001_Rev{rev['rev']}.pdf", doc_no="SOP-QA-001",
        title="Incoming Inspection of Purchased Components", doc_type="sop",
        revision=rev["rev"], date=rev["date"],
        blocks=blocks + _approval("A. Kulkarni", "R. Mehta (Quality Manager)"),
        is_latest=rev["rev"] == "2", supersedes="SOP-QA-001 Rev 1" if rev["rev"] == "2" else None,
    )


def sop_torque() -> DocSpec:
    blocks: list[Block] = [
        H("1. Purpose"),
        P("To make sure every bolted joint on heat exchangers and valves is tightened to the torque "
          "given in the current part specification."),
        H("2. Procedure"),
        Bullets([
            "Step 1: Look up the torque value in the latest revision of the part specification. Never use a value from memory.",
            "Step 2: Use a calibrated click-type torque wrench (see SOP-QA-004).",
            "Step 3: Tighten in a cross pattern in three passes: 30%, 70% and 100% of the specified torque.",
            "Step 4: A second operator verifies 10% of joints with a dial torque wrench.",
            "Step 5: Mark verified bolts with a yellow paint dot.",
        ]),
        H("3. Records"),
        P(f"Torque verification records are kept for {F.TORQUE_RECORD_RETENTION_YEARS} years from the date of shipment."),
    ]
    return DocSpec("SOP-QA-002.pdf", "SOP-QA-002", "Torque Verification of Bolted Joints", "sop", "3", "2026-02-12",
                   blocks + _approval("S. Rao", "R. Mehta (Quality Manager)"))


def sop_nonconforming() -> DocSpec:
    blocks: list[Block] = [
        H("1. Purpose"),
        P("To prevent nonconforming material from being used or shipped by mistake."),
        H("2. Identification and segregation"),
        P(f"Nonconforming parts are marked with a {F.QUARANTINE_TAG} tag and moved to the locked quarantine "
          "area within one shift."),
        H("3. Disposition"),
        Bullets([
            "Rework: allowed only with a written rework instruction.",
            "Scrap: parts are destroyed and recorded in the scrap log.",
            "Return to supplier: a supplier corrective action request (SCAR) is raised.",
            f"Use-as-is: requires approval by the Material Review Board, made up of {F.MRB_MEMBERS}.",
        ]),
        H("4. Records"),
        P("Every nonconformance is logged in the NCR register with part code, quantity, defect and disposition."),
    ]
    return DocSpec("SOP-QA-003.pdf", "SOP-QA-003", "Control of Nonconforming Material", "sop", "2", "2025-09-01",
                   blocks + _approval("A. Kulkarni", "R. Mehta (Quality Manager)"))


def sop_calibration() -> DocSpec:
    blocks: list[Block] = [
        H("1. Purpose"),
        P("To keep measuring and torque tools accurate."),
        H("2. Calibration intervals"),
        Table(["Instrument", "Interval", "Tolerance"],
              [["Torque wrenches", F.CALIBRATION_INTERVAL, F.CALIBRATION_TOLERANCE],
               ["Vernier calipers", "every 12 months", "±0.02 mm"],
               ["Pressure gauges", "every 12 months", "±1% of full scale"]]),
        H("3. Out-of-tolerance tools"),
        P("A tool found out of tolerance is withdrawn immediately. Quality reviews all parts checked with it "
          "since its last good calibration."),
    ]
    return DocSpec("SOP-QA-004.pdf", "SOP-QA-004", "Calibration of Measuring and Torque Tools", "sop", "4", "2026-01-20",
                   blocks + _approval("V. Shah", "R. Mehta (Quality Manager)"))


def sop_final(line: int) -> DocSpec:
    leak = F.LINE1_LEAK_TEST if line == 1 else F.LINE2_LEAK_TEST
    doc_no = "SOP-QA-005" if line == 1 else "SOP-QA-005A"
    blocks: list[Block] = [
        H("1. Purpose"),
        P(f"Final inspection of finished heat exchangers on Assembly Line {line} before packing."),
        H("2. Procedure"),
        Bullets([
            "Step 1: Check the traveller card is complete and signed for all operations.",
            "Step 2: Verify the nameplate: part code, serial number and pressure rating.",
            "Step 3: Visual check of all welds, brazed joints and gasket seating.",
            "Step 4: Check bolt torque marks (yellow paint dot) per SOP-QA-002.",
            "Step 5: Measure overall length, width and port positions against the drawing.",
            f"Step 6: Leak test: {leak}.",
            "Step 7: Fit port caps, attach the inspection label and release to packing.",
        ]),
        H("3. Records"),
        P("Results are entered in the final inspection log for the serial number."),
    ]
    return DocSpec(f"{doc_no}.pdf", doc_no, f"Final Inspection - Assembly Line {line}", "sop", "1", "2026-03-05",
                   blocks + _approval("S. Rao", "R. Mehta (Quality Manager)"))


# ---------- Specs ----------


def spec_hx4421(rev: str) -> DocSpec:
    part = F.HX4421_REV_A if rev == "A" else F.HX4421_REV_B
    date = F.HX4421_REV_A_DATE if rev == "A" else F.HX4421_REV_B_DATE
    rows = [
        ["Part code", part.code], ["Description", part.name], ["Plate material", part.material],
        ["Number of plates", "40"], ["Design pressure", "16 bar"], ["Gasket", f"{F.HX4421_GASKET} (EPDM)"],
        ["Tie-bolts", f"{F.HX4421_TIE_BOLT}, 8 pieces"],
        [f"Torque for {part.torque_item}", f"{part.torque_nm} Nm"], ["Plate pressing", part.process_machine],
    ]
    blocks: list[Block] = [H("1. Technical data"), Table(["Characteristic", "Requirement"], rows)]
    if rev == "B":
        blocks += [H("2. Change from Rev A"),
                   P(f"Tie-bolt torque raised from {F.HX4421_REV_A.torque_nm} Nm to {F.HX4421_REV_B.torque_nm} Nm "
                     f"because of {F.HX4421_REV_B_REASON}.")]
    return DocSpec(f"SPEC-HX-4421_Rev{rev}.pdf", "SPEC-HX-4421", "Specification HX-4421 Plate Heat Exchanger",
                   "spec", rev, date, blocks, is_latest=rev == "B",
                   supersedes="SPEC-HX-4421 Rev A" if rev == "B" else None)


def spec_hx4412() -> DocSpec:
    p = F.HX4412
    rows = [["Part code", p.code], ["Description", p.name], ["Plate material", p.material],
            ["Number of plates", "20"], ["Joining", f"Vacuum brazing on {p.process_machine}"],
            [f"Torque for {p.torque_item}", f"{p.torque_nm} Nm"], ["Design pressure", "30 bar"]]
    return DocSpec("SPEC-HX-4412.pdf", "SPEC-HX-4412", "Specification HX-4412 Brazed Heat Exchanger", "spec", "C",
                   "2026-04-10", [H("1. Technical data"), Table(["Characteristic", "Requirement"], rows)])


def spec_vb2207() -> DocSpec:
    p, t = F.VB2207, F.VB2207_LEAK_TEST
    rows = [["Part code", p.code], ["Description", p.name], ["Body material", p.material],
            ["Body supplier", "Ostrava Precision Castings s.r.o."], ["Machining", p.process_machine],
            [f"Torque for {p.torque_item}", f"{p.torque_nm} Nm"],
            ["Seat leak test", f"{t['pressure_bar']} bar air for {t['duration_s']} seconds, {t['criterion']}"]]
    return DocSpec("SPEC-VB-2207.pdf", "SPEC-VB-2207", "Specification VB-2207 Ball Valve DN50", "spec", "B",
                   "2026-02-28", [H("1. Technical data"), Table(["Characteristic", "Requirement"], rows)])


def spec_gk118() -> DocSpec:
    g = F.GASKET_GK118
    rows = [["Part code", g["code"]], ["Material", g["material"]], ["Hardness", g["hardness"]],
            ["Temperature range", g["temp_range"]], ["Approved supplier", g["supplier"]],
            ["Used on", "HX-4421 plate heat exchanger"]]
    return DocSpec("SPEC-GK-118.pdf", "SPEC-GK-118", "Specification GK-118 EPDM Plate Gasket", "spec", "A",
                   "2025-03-01", [H("1. Technical data"), Table(["Characteristic", "Requirement"], rows)])


# ---------- QC reports ----------


def _defect_table(month: str) -> Table:
    rows = [[m, p, d, str(c)] for m, p, d, c in F.month_rows(month)]
    rows.append(["Total", "", "", str(F.month_total(month))])
    return Table(["Machine", "Part", "Defect type", "Count"], rows)


def qc_report(month: str) -> DocSpec:
    name = F.MONTH_NAMES[month]
    blocks: list[Block] = [
        H("1. Summary"),
        P(f"This report lists all defects recorded at Plant 2 in {name}, by machine, part and defect type."),
        H("2. Defects by machine"),
        _defect_table(month),
    ]
    columns = 1
    if month == "2026-09":
        y = F.FIRST_PASS_YIELD_SEP
        blocks += [H("3. First-pass yield"), P("First-pass yield per assembly line is shown in the figure below."),
                   Chart("First-pass yield by line (%)", list(y), list(y.values()), "%")]
    if month == "2026-11":
        s = F.SCRAP_COST_NOV_EUR
        blocks += [H("3. Scrap cost"), P("Scrap cost by part for the month is shown in the figure below."),
                   Chart("Scrap cost by part (EUR)", list(s), list(s.values()), "EUR")]
    if month in F.CORRECTIVE_ACTIONS:
        issue, action, owner, due = F.CORRECTIVE_ACTIONS[month]
        if month == "2026-10":
            columns = 2  # layout trap: corrective action sits in the right-hand column
            blocks += [P("Defect counts are taken from the NCR register at month end. "
                         "Rework that passed re-inspection is not counted as a defect."),
                       ColumnBreak()]
        blocks += [H("Corrective actions"),
                   P(f"Issue: {issue}. Action: {action}. Owner: {owner}. Due date: {due}.")]
    return DocSpec(f"QC-{month}.pdf", f"QC-{month}", f"Monthly Quality Report - {name}", "qc_report", "1",
                   f"{month}-28" if month != "2026-11" else "2026-11-30", blocks, columns=columns)


# ---------- Contracts ----------


def contract(c: F.Contract) -> DocSpec:
    blocks: list[Block] = [
        H("1. Parties"),
        P(f"This supply agreement is made between {F.COMPANY} (the Buyer) and {c.supplier}, {c.country} (the Supplier)."),
        H("2. Scope of supply"),
        P(f"The Supplier shall deliver {c.supplies} according to the Buyer's specifications and purchase orders."),
        H("3. Term"),
        P(f"This agreement starts on {c.start} and ends on {c.end}."),
    ]
    n = 4
    if c.renewal_clause:
        blocks += [H(f"{n}. Renewal"),
                   P(f"This agreement renews automatically for further periods of 12 months unless either party gives "
                     f"written notice at least {F.RENEWAL_NOTICE_DAYS} days before the end of the current term.")]
        n += 1
    if c.warranty_months is not None:
        blocks += [H(f"{n}. Warranty"),
                   P(f"The Supplier warrants that all goods are free from defects in material and workmanship for "
                     f"{c.warranty_months} months from delivery. Defective goods are replaced free of charge.")]
        n += 1
    blocks += [H(f"{n}. Quality"),
               P("The Supplier shall maintain an ISO 9001 certified quality system and accept the Buyer's incoming "
                 "inspection results (SOP-QA-001)."),
               H(f"{n + 1}. Payment"), P("Payment is due 60 days after receipt of a correct invoice."),
               H(f"{n + 2}. Governing law"), P("This agreement is governed by the laws of India.")]
    return DocSpec(f"{c.file_no}.pdf", c.file_no, f"Supply Agreement - {c.supplier}", "contract", "1", c.start,
                   blocks, access_level="confidential", department="procurement")


# ---------- Bulletin (two columns) ----------


def bulletin_q3() -> DocSpec:
    leak = F.defect_series("BRAZE-02", "leak")[:3]
    gasket = F.defect_series("ASSY-1", "gasket misalignment")[:3]
    blocks: list[Block] = [
        H("Message from the Quality Manager"),
        P("Q3 2026 was a mixed quarter. We fixed one long-standing problem and found a new one. "
          "Thank you to everyone on the shop floor for reporting issues early."),
        H("Good news: gaskets"),
        P(f"Gasket misalignment on HX-4421 fell from {gasket[0]} in July to {gasket[2]} in September after "
          "SOP-QA-001 Rev 2 added a hardness check at goods-in."),
        H("Watch out: brazing leaks"),
        P(f"Leak defects on HX-4412 from brazing furnace BRAZE-02 increased every month this quarter: "
          f"{leak[0]} in July, {leak[1]} in August and {leak[2]} in September. Maintenance is investigating."),
        H("Porosity on valve bodies"),
        P("Porosity on VB-2207 bodies machined on CNC-07 stays high. The castings come from Ostrava Precision Castings."),
        ColumnBreak(),
        H("Customer complaints"),
        P(f"In Q3 we opened {F.Q3_COMPLAINTS_OPENED} customer complaints and closed {F.Q3_COMPLAINTS_CLOSED}."),
        H("Audit"),
        P(f"Plant 2 passed the {F.Q3_AUDIT}."),
        H("Reminder"),
        P("Always check the latest revision of a specification before setting torque. HX-4421 is now Rev B."),
    ]
    return DocSpec("QB-2026-Q3.pdf", "QB-2026-Q3", "Quality Bulletin Q3 2026", "default", "1", "2026-10-05",
                   blocks, columns=2)


def all_documents() -> list[DocSpec]:
    return [
        sop_incoming(F.SOP001_REV1), sop_incoming(F.SOP001_REV2), sop_torque(), sop_nonconforming(),
        sop_calibration(), sop_final(1), sop_final(2),
        spec_hx4421("A"), spec_hx4421("B"), spec_hx4412(), spec_vb2207(), spec_gk118(),
        *[qc_report(m) for m in F.MONTHS],
        *[contract(c) for c in F.CONTRACTS],
        bulletin_q3(),
    ]
