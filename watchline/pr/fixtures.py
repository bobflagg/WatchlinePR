"""Capture a test case's read-only query results as a fixture, and compare fixtures.

A fixture holds the raw rows the collectors read (lots, landlords, edges, PLUTO districts), so tests run offline.
Rows are sorted so captures are stable and diffs are small.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from watchline.pr import queries
from watchline.pr.collectors.dos import dos_keys
from watchline.pr.names import contact_name, normalize_name, street_prefix

# name -> (Watchline portfolio id, Assembly District). Names match tests/fixtures/<name>.json.
CASES: dict[str, tuple[str, int]] = {
    "case1_40068-1": ("40068-1", 86),
    "case2_12250-1": ("12250-1", 86),
    "case3_67848-1": ("67848-1", 86),
    "case4_73276-1": ("73276-1", 86),
    "case5_9201-1": ("9201-1", 86),
    "case6_55513-1": ("55513-1", 86),
    "case7_53561-1": ("53561-1", 86),
    "case8_51746-1": ("51746-1", 86),
    "case9_10594-1": ("10594-1", 86),
}

Runner = Callable[[queries.Query, dict[str, Any]], list[dict[str, Any]]]


def _plain(value: Any) -> Any:
    """Make a database value JSON-safe: dates become ISO strings, decimals become floats, lists are sorted."""
    if isinstance(value, list):
        return sorted(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if value.__class__.__name__ == "Decimal":
        return float(value)
    return value


def _clean(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: _plain(v) for k, v in row.items()} for row in rows]


def capture(
    portfolio_id: str, ad: int, run_cypher: Runner, run_sql: Runner, run_watchline_sql: Runner | None = None
) -> dict[str, Any]:
    """Run the collectors' queries and return a fixture dict. Read-only. The provenance sections need the Watchline runner."""
    params = {"portfolio_id": portfolio_id}
    lots = sorted(_clean(run_cypher(queries.PORTFOLIO_LOTS, params)), key=lambda r: r["bbl"])
    landlords = sorted(_clean(run_cypher(queries.PORTFOLIO_LANDLORDS, params)), key=lambda r: r["nodeId"])
    edges = sorted(
        _clean(run_cypher(queries.PORTFOLIO_EDGES, params)), key=lambda r: (r["source"], r["target"], r["edgeType"])
    )
    bbls = [r["bbl"] for r in lots]
    pluto = sorted(_clean(run_sql(queries.LOT_ASSEMBLY_DISTRICT, {"bbls": bbls})), key=lambda r: r["bbl"])
    deeds = sorted(
        _clean(run_cypher(queries.PORTFOLIO_DEEDS, params)),
        key=lambda r: (r["bbl"], r["recordedDate"] or "", r["documentId"] or ""),
    )
    hpd = sorted(
        _clean(run_sql(queries.LOT_HPD_CONTACTS, {"bbls": bbls})),
        key=lambda r: json.dumps(r, sort_keys=True, default=str),
    )
    acris_docs = sorted(
        _clean(run_sql(queries.ACRIS_SHARED_DOCS, {"bbls": bbls, "doctypes": list(queries.ACRIS_FINANCING_DOCTYPES)})),
        key=lambda r: r["documentid"],
    )
    acris_parties = sorted(
        _clean(run_sql(queries.ACRIS_PARTIES, {"documentids": [r["documentid"] for r in acris_docs]})) if acris_docs else [],
        key=lambda r: (r["documentid"], r["partytype"], r["name"] or ""),
    )
    doc_ids = sorted({r["documentId"] for r in deeds if r.get("documentId")})
    doc_dates = sorted(_clean(run_sql(queries.ACRIS_DOC_DATES, {"documentids": doc_ids})), key=lambda r: r["documentid"]) if doc_ids else []
    prefixes = sorted({p for p in (street_prefix(r.get("businessAddress")) for r in landlords) if p})
    hubs = sorted(_clean(run_cypher(queries.ADDRESS_USAGE, {"prefixes": prefixes})), key=lambda r: r["pre"]) if prefixes else []
    people = sorted({" ".join(f"{r.get('firstname') or ''} {r.get('lastname') or ''}".upper().split())
                     for r in hpd if r["type"] in ("HeadOfficer", "IndividualOwner") and not r.get("corporationname")})
    footprints = sorted(_clean(run_sql(queries.HPD_PERSON_FOOTPRINT, {"names": people})), key=lambda r: r["name"]) if people else []
    managers = sorted({contact_name(r) for r in hpd if r["type"] in ("Agent", "SiteManager")} - {""})
    manager_footprints = sorted(_clean(run_sql(queries.HPD_MANAGER_FOOTPRINT, {"names": managers})), key=lambda r: r["name"]) if managers else []
    dos_names = sorted({normalize_name(g) for r in deeds for g in r["grantees"]} |
                       {normalize_name(r.get("corporationname") or "") for r in hpd if r["type"] in ("CorporateOwner", "Agent", "SiteManager")} - {""})
    dos_keys_ = sorted({k for n in dos_names for k in dos_keys(n)})
    dos = sorted(_clean(run_cypher(queries.DOS_BY_NAMEKEY, {"keys": dos_keys_})), key=lambda r: (r["nameKey"], r["dosId"] or "")) if dos_keys_ else []
    litigation = sorted(_clean(run_sql(queries.HPD_LITIGATION, {"bbls": bbls})), key=lambda r: (r["bbl"], r["litigationid"]))
    in_ad = [r["bbl"] for r in pluto if r.get("assem_dist") not in (None, "") and int(r["assem_dist"]) == int(ad)]
    nodeids = sorted(r["nodeId"] for r in landlords)
    provenance = {}
    if run_watchline_sql is not None:
        provenance = {
            "prov_deeds": sorted(_clean(run_watchline_sql(queries.PROVENANCE_DEEDS, {"nodeids": nodeids})), key=lambda r: (r["documentid"], r["nodeid"])),
            "prov_curated": sorted(_clean(run_watchline_sql(queries.PROVENANCE_CURATED, {"nodeids": nodeids})), key=lambda r: (r["entry_id"], r["nodeid"])),
            "prov_splink": sorted(_clean(run_watchline_sql(queries.PROVENANCE_SPLINK, {"nodeids": nodeids})), key=lambda r: (r["owner_id"], r["nodeid"], r["record_id"])),
            "prov_company": sorted(_clean(run_watchline_sql(queries.PROVENANCE_COMPANY, {"nodeids": nodeids})), key=lambda r: (r["corporation"], r["nodeid"])),
        }
    return {
        "portfolio_id": portfolio_id,
        "ad": ad,
        "expect": {"lots": len(lots), "landlords": len(landlords), "edges": len(edges), "in_ad": in_ad},
        "lots": lots,
        "landlords": landlords,
        "edges": edges,
        "pluto": pluto,
        "deeds": deeds,
        "hpd": hpd,
        "hubs": hubs,
        "acris_docs": acris_docs,
        "acris_parties": acris_parties,
        "doc_dates": doc_dates,
        "footprints": footprints,
        "manager_footprints": manager_footprints,
        "dos": dos,
        "litigation": litigation,
        **provenance,
    }


SECTIONS_ADDED_LATER = ("deeds", "hpd", "hubs", "acris_docs", "acris_parties", "doc_dates", "footprints", "manager_footprints", "dos", "litigation", "prov_deeds", "prov_curated", "prov_company", "prov_splink")


def merge_missing(stored: dict[str, Any], captured: dict[str, Any]) -> list[str]:
    """Add sections a stored fixture lacks (deeds, hpd, hubs) from a fresh capture. Never changes existing keys,
    including the hand-checked 'expect'. Returns the sections added."""
    added = []
    for key in SECTIONS_ADDED_LATER:
        if key not in stored and key in captured:
            stored[key] = captured[key]
            added.append(key)
    return added


def _row_key(row: dict[str, Any]) -> str:
    return json.dumps(row, sort_keys=True, default=str)


def differences(stored: dict[str, Any], captured: dict[str, Any]) -> list[str]:
    """Describe how live data differs from a stored fixture (rows only; 'expect' is hand-checked)."""
    out: list[str] = []
    keys = {"lots": "bbl", "landlords": "nodeId", "pluto": "bbl"}
    for part, key in keys.items():
        old = {r[key]: r for r in stored[part]}
        new = {r[key]: r for r in captured[part]}
        for k in sorted(set(old) - set(new)):
            out.append(f"{part}: {k} was in the fixture, not in the live data")
        for k in sorted(set(new) - set(old)):
            out.append(f"{part}: {k} is in the live data, not in the fixture")
        for k in sorted(set(old) & set(new)):
            if old[k] != new[k]:
                out.append(f"{part}: {k} changed")
    edge_key = lambda r: (r["source"], r["target"], r["edgeType"])  # noqa: E731
    old_e = {edge_key(r): r for r in stored["edges"]}
    new_e = {edge_key(r): r for r in captured["edges"]}
    for k in sorted(set(old_e) ^ set(new_e)):
        out.append(f"edges: {k} differs in presence")
    for k in sorted(set(old_e) & set(new_e)):
        if old_e[k] != new_e[k]:
            out.append(f"edges: {k} changed")
    for part in SECTIONS_ADDED_LATER:
        if part not in stored or part not in captured:
            continue  # an older fixture without this section: nothing to compare
        old_rows = {_row_key(r) for r in stored[part]}
        new_rows = {_row_key(r) for r in captured[part]}
        for key in sorted(old_rows - new_rows):
            out.append(f"{part}: a stored row is not in the live data: {key[:100]}")
        for key in sorted(new_rows - old_rows):
            out.append(f"{part}: a live row is not in the fixture: {key[:100]}")
    return out
