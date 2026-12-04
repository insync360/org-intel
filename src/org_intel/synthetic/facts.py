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


CONTRACTS = [
    Contract("CTR-2025-014", "Nordseal GmbH", "Germany", "EPDM gaskets GK-118", "2025-04-01", "2027-03-31", True, 24),
    Contract("CTR-2025-021", "Ostrava Precision Castings s.r.o.", "Czech Republic", "CF8M valve body castings for VB-2207", "2025-06-01", "2027-03-31", False, 12),
    Contract("CTR-2026-003", "Bharat Steel Plates Pvt. Ltd.", "India", "SS316L heat-exchanger plates for HX-4421", "2026-01-15", "2027-01-14", True, None),
    Contract("CTR-2026-009", "Lakeside Fasteners Inc.", "USA", "TB-M16 tie-bolts for HX-4421", "2026-02-01", "2027-01-31", False, None),
]
RENEWAL_NOTICE_DAYS = 90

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

MONTHS = ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]
MONTH_NAMES = {"2026-07": "July 2026", "2026-08": "August 2026", "2026-09": "September 2026",
               "2026-10": "October 2026", "2026-11": "November 2026"}

# (machine, part, defect type) -> counts per month (Jul..Nov)
DEFECTS: dict[tuple[str, str, str], list[int]] = {
    ("BRAZE-02", "HX-4412", "leak"): [3, 5, 8, 12, 15],
    ("CNC-07", "VB-2207", "porosity"): [9, 7, 11, 14, 6],
    ("PRESS-03", "HX-4421", "dimensional"): [4, 6, 5, 3, 2],
    ("ASSY-1", "HX-4421", "gasket misalignment"): [12, 10, 6, 4, 3],
    ("CNC-11", "VB-2207", "surface scratch"): [2, 3, 2, 4, 3],
}


def month_rows(month: str) -> list[tuple[str, str, str, int]]:
    i = MONTHS.index(month)
    return [(m, p, d, counts[i]) for (m, p, d), counts in DEFECTS.items()]


def month_total(month: str) -> int:
    return sum(row[3] for row in month_rows(month))


def defect_series(machine: str, defect: str) -> list[int]:
    return next(c for (m, _, d), c in DEFECTS.items() if m == machine and d == defect)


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
