"""The knowledge graph (M8), built from the Postgres fact tables on each request.

    machine --has_defects_on--> part --uses--> component --supplied_by--> supplier --under_contract--> contract

Rows come in already filtered by the caller's access level (read as the reader role), so the graph can never show
something the user may not see. Which tables and columns hold what comes from `graph:` in client.yaml.
The JSON shape (`to_dict`) is the contract with the web app; a later Neo4j milestone keeps it.
"""

import re
from collections import Counter
from decimal import Decimal
from dataclasses import dataclass, field
from typing import Any

from org_intel.config.client_config import GraphConfig

MACHINE, PART, COMPONENT, SUPPLIER, CONTRACT = "machine", "part", "component", "supplier", "contract"
HAS_DEFECTS_ON, USES, SUPPLIED_BY, UNDER_CONTRACT = "has_defects_on", "uses", "supplied_by", "under_contract"
NODE_TYPES = (MACHINE, PART, COMPONENT, SUPPLIER, CONTRACT)

# How a component was matched to a contract's supplier (shown on the link, so the page can explain it)
BY_SPEC_SUPPLIER, BY_CODE, BY_PART_AND_WORD = "supplier named in the spec", "component code in the scope", \
    "part code and component word in the scope"

_WORD = re.compile(r"[a-z0-9][a-z0-9-]*")


def key(text: str) -> str:
    """Comparable form of a name: lower case, punctuation and spaces squeezed ("Nordseal GmbH." -> "nordseal gmbh")."""
    return " ".join(re.sub(r"[^a-z0-9 -]", " ", str(text).lower()).split())


def words(text: str) -> set[str]:
    return set(_WORD.findall(str(text).lower()))


def same_company(a: str, b: str) -> bool:
    """Equal, or one name is the start of the other ("Lakeside Fasteners" / "Lakeside Fasteners Inc.")."""
    ka, kb = key(a), key(b)
    return bool(ka and kb) and (ka == kb or ka.startswith(kb + " ") or kb.startswith(ka + " "))


@dataclass
class Node:
    id: str
    type: str
    label: str
    props: dict[str, Any] = field(default_factory=dict)
    sources: set[str] = field(default_factory=set)


@dataclass
class Link:
    source: str
    target: str
    type: str
    props: dict[str, Any] = field(default_factory=dict)
    sources: set[str] = field(default_factory=set)


class Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, Node] = {}
        self.links: dict[tuple[str, str, str], Link] = {}

    def node(self, type_: str, label: str, source: str = "", **props: Any) -> str:
        node_id = f"{type_}:{key(label)}"
        node = self.nodes.setdefault(node_id, Node(node_id, type_, str(label)))
        node.props.update({k: v for k, v in props.items() if v not in (None, "")})
        if source:
            node.sources.add(source)
        return node_id

    def link(self, source: str, target: str, type_: str, origin: str = "", **props: Any) -> Link:
        link = self.links.setdefault((source, target, type_), Link(source, target, type_))
        link.props.update(props)
        if origin:
            link.sources.add(origin)
        return link

    def to_dict(self) -> dict[str, Any]:
        degree = Counter([lk.source for lk in self.links.values()] + [lk.target for lk in self.links.values()])
        order = {t: i for i, t in enumerate(NODE_TYPES)}
        nodes = sorted(self.nodes.values(), key=lambda n: (order.get(n.type, 99), n.label))
        return {
            "nodes": [{"id": n.id, "type": n.type, "label": n.label, "links": degree[n.id], "props": _plain(n.props),
                       "sources": sorted(n.sources)} for n in nodes],
            "links": [{"source": lk.source, "target": lk.target, "type": lk.type, "props": _plain(lk.props),
                       "sources": sorted(lk.sources)} for lk in self.links.values()],
            "counts": {"nodes": len(nodes), "links": len(self.links),
                       "by_type": {t: sum(1 for n in nodes if n.type == t) for t in NODE_TYPES}},
            "built_from": "postgres",
        }


def _plain(value: Any) -> Any:
    """JSON-friendly: dates and decimals become strings or numbers."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (bool, int, float, str)) or value is None:
        return value
    if isinstance(value, Decimal):
        return int(value) if value == int(value) else float(value)
    return str(value)


def build_graph(defects: list[dict[str, Any]], components: list[dict[str, Any]], contracts: list[dict[str, Any]],
                cfg: GraphConfig) -> dict[str, Any]:
    g = Graph()
    _add_defects(g, defects, cfg)
    _add_components_and_suppliers(g, components, contracts, cfg)
    return g.to_dict()


def _add_defects(g: Graph, rows: list[dict[str, Any]], cfg: GraphConfig) -> None:
    c = cfg.defects
    for row in rows:
        if not row.get(c.machine) or not row.get(c.part):
            continue
        machine = g.node(MACHINE, row[c.machine], row["source"])
        part = g.node(PART, row[c.part])
        link = g.link(machine, part, HAS_DEFECTS_ON, row["source"])
        count = int(row.get(c.count) or 0)
        link.props["defects"] = link.props.get("defects", 0) + count
        kinds = link.props.setdefault("defect_types", {})
        kinds[row[c.kind]] = kinds.get(row[c.kind], 0) + count


def _add_components_and_suppliers(g: Graph, components: list[dict[str, Any]], contracts: list[dict[str, Any]],
                                  cfg: GraphConfig) -> None:
    c, k = cfg.components, cfg.contracts
    for row in components:
        code, name = row.get(c.code) or "", row.get(c.component) or ""
        if not row.get(c.part) or not (code or name):  # the value check may have refused one of them
            continue
        part = g.node(PART, row[c.part], row["source"])
        component = g.node(COMPONENT, code or name, row["source"], name=name or None, code=code or None)
        g.link(part, component, USES, row["source"])

        matched = False
        for contract in contracts:
            how = match_rule(row, contract, cfg)
            if how is None:
                continue
            matched = True
            supplier = g.node(SUPPLIER, contract[k.supplier], contract["source"],
                              **({"country": contract.get("country")} if "country" in k.details else {}))
            g.link(component, supplier, SUPPLIED_BY, contract["source"], matched_by=how)
            doc = g.node(CONTRACT, contract.get("doc_no") or contract["source"], contract["source"],
                         **{d: contract.get(d) for d in k.details if d != "country"})
            g.link(supplier, doc, UNDER_CONTRACT, contract["source"])
        if not matched and row.get(c.supplier):  # the spec names a supplier, but no contract is visible to this user
            supplier = g.node(SUPPLIER, row[c.supplier], row["source"])
            g.link(component, supplier, SUPPLIED_BY, row["source"], matched_by=BY_SPEC_SUPPLIER)


def match_rule(component: dict[str, Any], contract: dict[str, Any], cfg: GraphConfig) -> str | None:
    """Which rule links this component to this contract's supplier, or None. See docs/explain/M8.md (Part C)."""
    c, k = cfg.components, cfg.contracts
    supplies = str(contract.get(k.supplies) or "")
    spec_supplier = component.get(c.supplier)
    if spec_supplier and same_company(spec_supplier, contract.get(k.supplier, "")):
        return BY_SPEC_SUPPLIER
    scope = words(supplies)  # whole words: "TB-M16" never matches "TB-M160", "plate" never matches "plates"
    code = component.get(c.code)
    if code and str(code).lower() in scope:
        return BY_CODE
    name_words = {w for w in words(component.get(c.component, "")) if len(w) >= cfg.min_match_word}
    if str(component.get(c.part, "")).lower() in scope and name_words & scope:
        return BY_PART_AND_WORD
    return None
