"""The fact sheet: the single source of truth for the synthetic plant.

Documents (documents.py) and golden answers (golden.py) are both built from these values,
so they can never disagree. Change a fact here and both follow.
"""

from dataclasses import dataclass

COMPANY = "Kestrel Thermal Components Ltd."
PLANT = "Plant 2, Quality Department"
DEPARTMENT = "quality"


@dataclass(frozen=True)
class Part:
    code: str
    name: str
    material: str
    torque_nm: int  # main bolt torque
    torque_item: str  # what the torque applies to
    process_machine: str


# HX-4421 changes between spec revisions (version trap); HX-4412 is a look-alike code (exact_id trap).
HX4421_REV_A = Part("HX-4421", "Plate heat exchanger PHE-40", "stainless steel SS316L", 45, "tie-bolts", "PRESS-03")
HX4421_REV_B = Part("HX-4421", "Plate heat exchanger PHE-40", "stainless steel SS316L", 52, "tie-bolts", "PRESS-03")
HX4412 = Part("HX-4412", "Brazed heat exchanger BHE-20", "stainless steel SS304", 28, "mounting studs", "BRAZE-02")
VB2207 = Part("VB-2207", "Ball valve DN50", "cast stainless CF8M", 35, "body bolts", "CNC-07")

HX4421_REV_A_DATE = "2025-11-03"
HX4421_REV_B_DATE = "2026-09-15"
HX4421_REV_B_REASON = "field reports of gasket weeping at 45 Nm under thermal cycling"
HX4421_GASKET = "GK-118"
HX4421_TIE_BOLT = "TB-M16"

GASKET_GK118 = {
    "code": "GK-118",
    "material": "EPDM",
    "hardness": "70 ±5 Shore A",
    "temp_range": "-30 °C to +150 °C",
    "supplier": "Nordseal GmbH",
}

VB2207_LEAK_TEST = {"pressure_bar": 6, "duration_s": 60, "criterion": "zero visible bubbles"}


@dataclass(frozen=True)
class Contract:
    file_no: str
    supplier: str
    country: str
    supplies: str
    start: str
    end: str
    renewal_clause: bool
    warranty_months: int | None  # None = no warranty clause at all
    notice_days: int = 90  # renewal notice period (only written when renewal_clause)


CONTRACTS = [
    Contract("CTR-2025-014", "Nordseal GmbH", "Germany", "EPDM gaskets GK-118", "2025-04-01", "2027-03-31", True, 24),
    Contract("CTR-2025-021", "Ostrava Precision Castings s.r.o.", "Czech Republic", "CF8M valve body castings for VB-2207", "2025-06-01", "2027-03-31", False, 12),
    Contract("CTR-2026-003", "Bharat Steel Plates Pvt. Ltd.", "India", "SS316L heat-exchanger plates for HX-4421", "2026-01-15", "2027-01-14", True, None),
    Contract("CTR-2026-009", "Lakeside Fasteners Inc.", "USA", "TB-M16 tie-bolts for HX-4421", "2026-02-01", "2027-01-31", False, None),
    # M6: four more contracts. All have a warranty AND auto-renewal (so Q24/Q25 stay true), but lengths and notice
    # periods vary, so "less than 24 months" / "not 90 days' notice" questions must look across all 8 contracts.
    Contract("CTR-2026-012", "Elbe Packaging GmbH", "Germany", "corrugated packaging cartons", "2026-03-01", "2027-02-28", True, 6, 30),
    Contract("CTR-2026-015", "Midlands Alloy Foils Ltd.", "United Kingdom", "nickel brazing filler foil", "2026-04-01", "2027-03-31", True, 36, 90),
    Contract("CTR-2026-018", "Deccan Safety Supplies Pvt. Ltd.", "India", "safety gloves and protective equipment", "2026-05-15", "2027-05-14", True, 12, 60),
    Contract("CTR-2026-022", "Great Lakes Forklift Parts Inc.", "USA", "spare parts for forklift trucks", "2026-07-01", "2027-06-30", True, 18, 60),
]

# SOP-QA-001 incoming inspection: Rev 2 changed the sample size and added a hardness check.
SOP001_REV1 = {"rev": "1", "date": "2025-03-10", "sample_size": 50, "hardness_check": False}
SOP001_REV2 = {"rev": "2", "date": "2026-08-01", "sample_size": 80, "hardness_check": True}
SOP001_AQL = "1.0"

TORQUE_RECORD_RETENTION_YEARS = 7
CALIBRATION_INTERVAL = "every 6 months or 5,000 cycles, whichever comes first"
CALIBRATION_TOLERANCE = "±4%"
QUARANTINE_TAG = "red"
MRB_MEMBERS = "the Quality Manager and the Engineering Lead"

# SOP-QA-005 (Line 1) vs SOP-QA-005A (Line 2): near-duplicates, the leak test step differs.
LINE1_LEAK_TEST = "hydrostatic pressure test at 10 bar for 5 minutes"
LINE2_LEAK_TEST = "helium leak test with a rejection limit of 1.0E-6 mbar·l/s"

# M6 added Jan-Jun 2026 (ALL_MONTHS = 11 monthly reports). MONTHS stays Jul-Nov: the period Q01-Q40 ask about.
ALL_MONTHS = [f"2026-{m:02d}" for m in range(1, 12)]
MONTHS = ALL_MONTHS[6:]
MONTH_NAMES = {m: f"{name} 2026" for m, name in zip(ALL_MONTHS, [
    "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November"])}

# (machine, part, defect type) -> counts per month (Jan..Nov). The last 5 values (Jul..Nov) are the M2 originals.
DEFECTS: dict[tuple[str, str, str], list[int]] = {
    ("BRAZE-02", "HX-4412", "leak"): [1, 2, 1, 2, 3, 2, 3, 5, 8, 12, 15],
    ("CNC-07", "VB-2207", "porosity"): [8, 10, 12, 9, 13, 11, 9, 7, 11, 14, 6],
    ("PRESS-03", "HX-4421", "dimensional"): [6, 5, 7, 4, 5, 6, 4, 6, 5, 3, 2],
    ("ASSY-1", "HX-4421", "gasket misalignment"): [15, 14, 16, 13, 15, 14, 12, 10, 6, 4, 3],
    ("CNC-11", "VB-2207", "surface scratch"): [2, 3, 3, 2, 4, 2, 2, 3, 2, 4, 3],
}


def month_rows(month: str) -> list[tuple[str, str, str, int]]:
    i = ALL_MONTHS.index(month)
    return [(m, p, d, counts[i]) for (m, p, d), counts in DEFECTS.items()]


def month_total(month: str) -> int:
    return sum(row[3] for row in month_rows(month))


def defect_series(machine: str, defect: str, months: list[str] | None = None) -> list[int]:
    """Counts for one machine + defect type over `months` (default: Jul-Nov, the M2 period)."""
    counts = next(c for (m, _, d), c in DEFECTS.items() if m == machine and d == defect)
    return [counts[ALL_MONTHS.index(month)] for month in (months or MONTHS)]


def machine_total(machine: str, months: list[str]) -> int:
    return sum(count for month in months for m, _, _, count in month_rows(month) if m == machine)


# Corrective actions written in the QC reports
CORRECTIVE_ACTIONS = {
    "2026-10": ("BRAZE-02 leaks", "replace the furnace vacuum door seal", "M. Iyer", "2026-11-20"),
    "2026-11": ("CNC-07 porosity", "new degassing step at the foundry (Ostrava)", "J. Novak", "2026-12-15"),
}

# Chart-only values (drawn as images, never as text): the `visual` tests
FIRST_PASS_YIELD_SEP = {"Line 1": 96.2, "Line 2": 93.8}
SCRAP_COST_NOV_EUR = {"HX-4421": 2150, "HX-4412": 4850, "VB-2207": 3300}

# Quality bulletin Q3 2026 (two-column newsletter)
Q3_COMPLAINTS_OPENED = 21
Q3_COMPLAINTS_CLOSED = 17
Q3_AUDIT = "ISO 9001 surveillance audit by TÜV on 2026-09-22 with 2 minor findings and no major findings"
