"""The knowledge graph builder (M8) with rows shaped like the real fact tables: no database."""

from pathlib import Path

import pytest

from org_intel.config.client_config import load_client_config
from org_intel.graph.builder import (BY_CODE, BY_PART_AND_WORD, BY_SPEC_SUPPLIER, build_graph, match_rule,
                                     same_company)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def cfg():
    return load_client_config(ROOT / "config" / "client.yaml").graph


DEFECTS = [
    {"source": "QC-2026-06.pdf", "machine": "CNC-07", "part": "VB-2207", "defect_type": "porosity", "defect_count": 10},
    {"source": "QC-2026-07.pdf", "machine": "CNC-07", "part": "VB-2207", "defect_type": "porosity", "defect_count": 12},
    {"source": "QC-2026-07.pdf", "machine": "ASSY-1", "part": "HX-4421", "defect_type": "gasket misalignment", "defect_count": 9},
    {"source": "QC-2026-07.pdf", "machine": "BRAZE-02", "part": "HX-4412", "defect_type": "leak", "defect_count": 5},
]
COMPONENTS = [
    {"source": "SPEC-HX-4421_RevB.pdf", "part": "HX-4421", "component": "EPDM plate gasket", "component_code": "GK-118", "supplier": None},
    {"source": "SPEC-GK-118.pdf", "part": "HX-4421", "component": "EPDM plate gasket", "component_code": "GK-118", "supplier": "Nordseal GmbH"},
    {"source": "SPEC-HX-4421_RevB.pdf", "part": "HX-4421", "component": "tie-bolts", "component_code": "TB-M16", "supplier": None},
    {"source": "SPEC-HX-4421_RevB.pdf", "part": "HX-4421", "component": "SS316L plates", "component_code": None, "supplier": None},
    {"source": "SPEC-VB-2207.pdf", "part": "VB-2207", "component": "CF8M valve body castings", "component_code": None,
     "supplier": "Ostrava Precision Castings s.r.o."},
]
CONTRACTS = [
    {"source": "CTR-2025-014.pdf", "doc_no": "CTR-2025-014", "supplier": "Nordseal GmbH", "country": "Germany",
     "supplies": "EPDM gaskets GK-118 according to the Buyer's specifications.", "end_date": "2027-03-31",
     "has_renewal_clause": True, "has_warranty_clause": True, "warranty_months": 24},
    {"source": "CTR-2026-009.pdf", "doc_no": "CTR-2026-009", "supplier": "Lakeside Fasteners Inc.", "country": "USA",
     "supplies": "TB-M16 tie-bolts for HX-4421 according to the Buyer's specifications", "end_date": "2027-01-31",
     "has_renewal_clause": False, "has_warranty_clause": False, "warranty_months": None},
    {"source": "CTR-2026-003.pdf", "doc_no": "CTR-2026-003", "supplier": "Bharat Steel Plates Pvt. Ltd.", "country": "India",
     "supplies": "SS316L heat-exchanger plates for HX-4421 according to the Buyer's specifications.", "end_date": "2027-01-14",
     "has_renewal_clause": True, "has_warranty_clause": False, "warranty_months": None},
    {"source": "CTR-2025-021.pdf", "doc_no": "CTR-2025-021", "supplier": "Ostrava Precision Castings s.r.o.",
     "country": "Czech Republic", "supplies": "CF8M valve body castings for VB-2207", "end_date": "2027-03-31",
     "has_renewal_clause": False, "has_warranty_clause": True, "warranty_months": 12},
    {"source": "CTR-2026-018.pdf", "doc_no": "CTR-2026-018", "supplier": "Deccan Safety Supplies Pvt. Ltd.",
     "country": "India", "supplies": "safety gloves and protective equipment", "end_date": "2027-05-14",
     "has_renewal_clause": True, "has_warranty_clause": True, "warranty_months": 12},
]


def _ids(graph, type_):
    return sorted(n["label"] for n in graph["nodes"] if n["type"] == type_)


def _has(graph, a, b, type_):
    return any(lk["source"] == a and lk["target"] == b and lk["type"] == type_ for lk in graph["links"])


def test_full_graph_as_confidential(cfg) -> None:
    g = build_graph(DEFECTS, COMPONENTS, CONTRACTS, cfg)
    assert _ids(g, "machine") == ["ASSY-1", "BRAZE-02", "CNC-07"]
    assert _ids(g, "component") == ["CF8M valve body castings", "GK-118", "SS316L plates", "TB-M16"]
    assert _ids(g, "contract") == ["CTR-2025-014", "CTR-2025-021", "CTR-2026-003", "CTR-2026-009"]  # gloves left out
    assert "Deccan Safety Supplies Pvt. Ltd." not in _ids(g, "supplier")
    # Q18's path: VB-2207 -> CF8M castings -> Ostrava -> CTR-2025-021
    assert _has(g, "part:vb-2207", "component:cf8m valve body castings", "uses")
    assert _has(g, "component:cf8m valve body castings", "supplier:ostrava precision castings s r o", "supplied_by")
    assert _has(g, "supplier:ostrava precision castings s r o", "contract:ctr-2025-021", "under_contract")
    assert g["counts"] == {"nodes": 18, "links": 15,
                           "by_type": {"machine": 3, "part": 3, "component": 4, "supplier": 4, "contract": 4}, "found": 18}


def test_defect_links_add_up_across_reports(cfg) -> None:
    g = build_graph(DEFECTS, [], [], cfg)
    link = next(lk for lk in g["links"] if lk["source"] == "machine:cnc-07")
    assert link["props"] == {"defects": 22, "defect_types": {"porosity": 22}}
    assert link["sources"] == ["QC-2026-06.pdf", "QC-2026-07.pdf"]


def test_same_component_from_two_specs_is_one_node(cfg) -> None:
    g = build_graph([], COMPONENTS, CONTRACTS, cfg)
    gasket = next(n for n in g["nodes"] if n["id"] == "component:gk-118")
    assert gasket["sources"] == ["CTR-2025-014.pdf", "SPEC-GK-118.pdf", "SPEC-HX-4421_RevB.pdf"] or \
        set(gasket["sources"]) >= {"SPEC-GK-118.pdf", "SPEC-HX-4421_RevB.pdf"}
    assert gasket["links"] == 2  # used by HX-4421, supplied by Nordseal


def test_internal_user_sees_spec_suppliers_but_no_contracts(cfg) -> None:
    g = build_graph(DEFECTS, COMPONENTS, [], cfg)  # contracts are confidential: Postgres returns none
    assert _ids(g, "contract") == []
    assert _ids(g, "supplier") == ["Nordseal GmbH", "Ostrava Precision Castings s.r.o."]


@pytest.mark.parametrize(("component", "contract", "rule"), [
    (COMPONENTS[1], CONTRACTS[0], BY_SPEC_SUPPLIER),
    (COMPONENTS[0], CONTRACTS[0], BY_CODE),
    (COMPONENTS[2], CONTRACTS[1], BY_CODE),
    (COMPONENTS[3], CONTRACTS[2], BY_PART_AND_WORD),
    (COMPONENTS[0], CONTRACTS[2], None),   # gasket vs "plates for HX-4421": "plate" is not "plates"
    (COMPONENTS[3], CONTRACTS[1], None),   # SS316L plates vs tie-bolts for HX-4421: no shared word
    (COMPONENTS[4], CONTRACTS[4], None),
])
def test_match_rules(cfg, component, contract, rule) -> None:
    assert match_rule(component, contract, cfg) == rule


def test_code_must_be_a_whole_word(cfg) -> None:
    bolts = dict(COMPONENTS[2])
    assert match_rule(bolts, {**CONTRACTS[1], "supplies": "TB-M160 studs for HX-9999"}, cfg) is None


def test_same_company() -> None:
    assert same_company("Lakeside Fasteners", "Lakeside Fasteners Inc.")
    assert same_company("Nordseal GmbH.", "nordseal gmbh")
    assert not same_company("Nord", "Nordseal GmbH") and not same_company("", "x")


def test_json_is_plain(cfg) -> None:
    import datetime
    import decimal
    import json
    rows = [{**CONTRACTS[3], "end_date": datetime.date(2027, 3, 31), "warranty_months": decimal.Decimal("12")}]
    g = build_graph([], COMPONENTS[4:], rows, cfg)
    contract = next(n for n in g["nodes"] if n["type"] == "contract")
    assert contract["props"]["end_date"] == "2027-03-31" and contract["props"]["warranty_months"] == 12
    json.dumps(g)


def test_component_with_only_a_code_is_kept(cfg) -> None:
    row = {"source": "SPEC-HX-4421_RevB.pdf", "part": "HX-4421", "component": None, "component_code": "GK-118", "supplier": None}
    g = build_graph([], [row], CONTRACTS[:1], cfg)
    assert _ids(g, "component") == ["GK-118"] and _ids(g, "contract") == ["CTR-2025-014"]
    empty = {**row, "component_code": None}
    assert build_graph([], [empty], [], cfg)["counts"]["nodes"] == 0


# --- M12.1: links the model found in any document --------------------------------------------------

def _link(source, a, at, rel, b, bt):
    return {"source": source, "from_name": a, "from_type": at, "relation": rel, "to_name": b, "to_type": bt}


def test_document_links_join_the_fact_graph_and_keep_their_words() -> None:
    cfg = load_client_config(ROOT / "config" / "client.yaml").graph
    links = [_link("MFG-005.pdf", "CNC-07", "machine", "uses", "TSC pump", "component"),
             _link("MFG-009.pdf", "cnc-07", "machine", "is cooled by", "TSC pump", "component"),
             _link("MFG-005.pdf", "TSC pump", "component", "part of", "TSC pump", "component")]  # a self-link: dropped
    g = build_graph([{"source": "QC.pdf", "machine": "CNC-07", "part": "VB-2207", "defect_type": "burr",
                      "defect_count": 2}], [], [], cfg, links)
    machine = [n for n in g["nodes"] if n["type"] == "machine"]
    assert len(machine) == 1 and machine[0]["sources"] == ["MFG-005.pdf", "MFG-009.pdf", "QC.pdf"]  # one node
    related = [lk for lk in g["links"] if lk["type"] == "related"]
    assert len(related) == 1 and related[0]["props"]["relations"] == ["uses", "is cooled by"]


def test_a_big_graph_keeps_the_best_linked_entities() -> None:
    cfg = load_client_config(ROOT / "config" / "client.yaml").graph.model_copy(update={"max_nodes": 3})
    links = [_link("A.pdf", "Hub", "system", "includes", f"Part {i}", "part") for i in range(5)]
    g = build_graph([], [], [], cfg, links)
    assert g["counts"]["nodes"] == 3 and g["counts"]["found"] == 6
    assert "system:hub" in [n["id"] for n in g["nodes"]]
    assert all(lk["source"] == "system:hub" for lk in g["links"]) and len(g["links"]) == 2
