"""Provenance collector: a hand-built portfolio, plus the real fixtures once they hold the provenance sections."""

import pytest

from tests.fakes import fake_cypher, fake_sql, fake_watchline_sql, load_fixture
from tests.test_deeds_hpd import fixture
from watchline.pr import fixtures
from watchline.pr.collectors.load_portfolio import load_portfolio
from watchline.pr.collectors.provenance import collect_provenance
from watchline.pr.collectors.scope_ad import scope_ad
from watchline.pr.ledger import Ledger


def edge(a, b, kind):
    return {"source": a, "target": b, "edgeType": kind, "weight": 1.0, "inWow": False, "inWatchline": True}


def built():
    fx = fixture()
    fx["landlords"] = [
        {"nodeId": 1, "name": "PAT OWNER", "businessAddress": None, "isMasked": False, "bbls": ["1", "2"]},
        {"nodeId": 2, "name": "34 TEST LLC", "businessAddress": None, "isMasked": False, "bbls": ["3"]},
        {"nodeId": 3, "name": "SAM ELSE", "businessAddress": None, "isMasked": False, "bbls": ["4", "5"]},
    ]
    fx["edges"] = [
        edge(1, 2, "CONNECTED_BY_DEED"), edge(1, 3, "CONNECTED_BY_CURATION"), edge(2, 3, "CONNECTED_BY_COMPANY"),
        edge(1, 2, "CONNECTED_BY_SPLINK"), edge(2, 3, "CONNECTED_BY_DEED"),
    ]
    fx["prov_deeds"] = [
        {"documentid": "DOC1", "nodeid": 1}, {"documentid": "DOC1", "nodeid": 2},
        {"documentid": "DOC2", "nodeid": 1}, {"documentid": "DOC2", "nodeid": 2},
    ]
    fx["prov_curated"] = [
        {"entry_id": "e1", "label": "Some Operator", "nodeid": 1}, {"entry_id": "e1", "label": "Some Operator", "nodeid": 3},
    ]
    return fx


def run(fx):
    portfolio = load_portfolio(fake_cypher(fx), fx["portfolio_id"])
    ledger = Ledger()
    scope = scope_ad(fake_sql(fx), portfolio, fx["ad"], ledger)
    found = collect_provenance(fake_watchline_sql(fx), portfolio, scope, ledger)
    return found, ledger


def test_a_shared_deed_and_a_curated_entry_explain_their_edges():
    found, ledger = run(built())
    kinds = {(l.kind, l.nodes): l for l in found.links}
    deed, curated = kinds[("deed", (1, 2))], kinds[("curated", (1, 3))]
    assert deed.references == ("DOC1", "DOC2") and deed.has_edge and curated.references == ("Some Operator",)
    assert deed.lots == ("1", "2", "3") and deed.in_ad == ("1", "2")        # lot 3 is in another district
    items = [i for i in ledger.items if i.kind == "graph_edge"]
    assert len(items) == 2 and all(i.tier == "medium" and i.role == "operation" for i in items)
    assert "not common ownership" in items[0].claim or "not common ownership" in items[1].claim


def test_edges_without_a_provenance_row_are_reported_not_trusted():
    found, _ = run(built())
    assert found.unchecked == ((2, 3, "CONNECTED_BY_DEED"),)
    assert found.unexplained == {"CONNECTED_BY_COMPANY": 1, "CONNECTED_BY_SPLINK": 1}


def test_a_document_on_one_node_only_is_no_link():
    fx = built()
    fx["prov_deeds"] = [{"documentid": "DOC9", "nodeid": 1}]
    fx["prov_curated"] = []
    found, ledger = run(fx)
    assert found.links == () and not [i for i in ledger.items if i.kind == "graph_edge"]


def test_district_links_come_first():
    fx = built()
    fx["prov_deeds"] += [{"documentid": "DOC3", "nodeid": 2}, {"documentid": "DOC3", "nodeid": 3}]
    found, _ = run(fx)
    assert found.links[0].in_ad and len(found.links[0].in_ad) >= len(found.links[-1].in_ad)


@pytest.mark.parametrize("name", [
    "case1_40068-1", "case2_12250-1", "case3_67848-1", "case4_73276-1",
    "case5_9201-1", "case6_55513-1", "case7_53561-1", "case8_51746-1",
])
def test_real_fixtures_have_a_consistent_provenance(name):
    fx = load_fixture(name)
    if "prov_deeds" not in fx:
        pytest.skip("run scripts/capture_fixtures.py --update to add the provenance sections")
    found, ledger = run(fx)
    deed_edges = {(e["source"], e["target"]) for e in fx["edges"] if e["edgeType"] == "CONNECTED_BY_DEED"}
    explained = {l.nodes for l in found.links if l.kind == "deed" and l.has_edge}
    assert explained | {(a, b) for a, b, t in found.unchecked if t == "CONNECTED_BY_DEED"} == deed_edges
    assert all(set(i.in_ad) <= set(i.lots) for i in ledger.items)
    company_edges = sum(e["edgeType"] == "CONNECTED_BY_COMPANY" for e in fx["edges"])
    explained_company = sum(1 for l in found.links if l.kind == "company" and l.has_edge)
    assert explained_company + found.unexplained.get("CONNECTED_BY_COMPANY", 0) == company_edges   # explained, or chained


def test_capture_adds_the_provenance_sections_when_given_a_watchline_runner():
    fx = built()
    captured = fixtures.capture(fx["portfolio_id"], fx["ad"], fake_cypher(fx), fake_sql(fx), fake_watchline_sql(fx))
    assert captured["prov_deeds"] == sorted(fx["prov_deeds"], key=lambda r: (r["documentid"], r["nodeid"]))
    assert captured["prov_curated"] == fx["prov_curated"]
    assert fixtures.differences(fx, captured) == []


def hpd_with(owner_companies=None, manager_side=None):
    from watchline.pr.collectors.hpd_roles import HpdFindings
    return HpdFindings(owner_companies=owner_companies or {}, owner_side={}, manager_side=manager_side or {}, agent_offices={},
                       unregistered=(), addresses={}, registrations={}, officers_of={}, principals={}, agents={})


def run_company(fx, hpd):
    portfolio = load_portfolio(fake_cypher(fx), fx["portfolio_id"])
    ledger = Ledger()
    scope = scope_ad(fake_sql(fx), portfolio, fx["ad"], ledger)
    return collect_provenance(fake_watchline_sql(fx), portfolio, scope, ledger, hpd), ledger


def company_case():
    fx = built()
    fx["prov_company"] = [{"corporation": "ACME HOLDINGS LLC", "nodeid": 2}, {"corporation": "ACME HOLDINGS LLC", "nodeid": 3}]
    return fx


def test_a_shared_corporate_owner_on_both_sides_is_medium_evidence():
    hpd = hpd_with(owner_companies={"3": ("Acme Holdings LLC",), "4": ("ACME HOLDINGS LLC",)})
    found, ledger = run_company(company_case(), hpd)
    link = next(l for l in found.links if l.kind == "company")
    assert link.basis == "owner" and link.has_edge and link.nodes == (2, 3) and link.references == ("ACME HOLDINGS LLC",)
    item = next(i for i in ledger.items if "ACME HOLDINGS LLC" in i.claim)
    assert item.tier == "medium" and "not proof of common ownership" in item.claim
    assert "CONNECTED_BY_COMPANY" not in found.unexplained        # the edge now has a reason


def test_a_shared_agent_only_is_management_not_ownership():
    hpd = hpd_with(manager_side={"Acme Holdings LLC": frozenset({"3", "4"})})
    found, ledger = run_company(company_case(), hpd)
    link = next(l for l in found.links if l.kind == "company")
    assert link.basis == "agent"
    item = next(i for i in ledger.items if "ACME HOLDINGS LLC" in i.claim)
    assert item.tier == "none" and "managing agent of buildings under both records" in item.claim


def test_identical_company_links_make_one_item_and_an_owner_plus_agent_is_mixed():
    fx = company_case()
    fx["landlords"].append({"nodeId": 4, "name": "34 TEST LLC", "businessAddress": None, "isMasked": False, "bbls": ["6"]})
    fx["prov_company"].append({"corporation": "ACME HOLDINGS LLC", "nodeid": 4})
    hpd = hpd_with(owner_companies={"3": ("ACME HOLDINGS LLC",)}, manager_side={"ACME HOLDINGS LLC": frozenset({"4", "6"})})
    found, ledger = run_company(fx, hpd)
    assert {l.basis for l in found.links if l.kind == "company"} == {"mixed", "agent"}
    items = [i for i in ledger.items if "ACME HOLDINGS LLC" in i.claim]
    assert len(items) >= 1 and all(i.tier == "none" for i in items)


def test_a_corporation_hpd_does_not_show_cannot_be_checked():
    found, ledger = run_company(company_case(), hpd_with())
    assert next(l for l in found.links if l.kind == "company").basis == "unverified"
    assert next(i for i in ledger.items if "ACME HOLDINGS LLC" in i.claim).tier == "none"


def test_a_chained_company_edge_stays_unexplained():
    found, _ = run(built())                      # a company edge with no shared-corporation row
    assert found.unexplained.get("CONNECTED_BY_COMPANY") == 1 and found.unexplained.get("CONNECTED_BY_SPLINK") == 1


def splink_case(addr_b="10 MAIN STREET", unmatched=0):
    fx = built()
    fx["edges"].append(edge(1, 3, "CONNECTED_BY_SPLINK"))
    base = {"biz_zip": "10001", "bbls": [], "sources": ["1:77:5"], "unmatched_records": unmatched}
    fx["prov_splink"] = [
        {**base, "owner_id": "o1", "nodeid": 1, "record_id": "r1", "name": "PAT OWNER", "biz_house": "10", "biz_street": "MAIN STREET"},
        {**base, "owner_id": "o1", "nodeid": 3, "record_id": "r3", "name": "PAT OWNER", "biz_house": addr_b.split()[0],
         "biz_street": " ".join(addr_b.split()[1:])},
    ]
    return fx


def test_splink_records_with_the_same_name_and_address_are_confirmed():
    found, ledger = run(splink_case())
    group = found.splink[0]
    assert group.basis == "confirmed" and group.nodes == (1, 3) and group.owner_id == "o1"
    assert "CONNECTED_BY_SPLINK" in found.unexplained and found.unexplained["CONNECTED_BY_SPLINK"] == 1   # the (1, 2) edge has no rows
    item = next(i for i in ledger.items if "Splink match" in i.claim)
    assert item.tier == "medium" and "10 MAIN" not in item.claim        # addresses are compared, never shown


def test_splink_records_at_different_addresses_are_not_used_as_evidence():
    found, ledger = run(splink_case(addr_b="999 ELSEWHERE AVENUE", unmatched=2))
    assert found.splink[0].basis == "name_only" and found.splink[0].unmatched == 2
    item = next(i for i in ledger.items if "Splink match" in i.claim)
    assert item.tier == "none" and "2 other records not listed" in item.claim and "ELSEWHERE" not in item.claim


def test_company_roles_stored_in_the_build_decide_the_basis():
    fx = company_case()
    fx["prov_company"] = [
        {"corporation": "ACME HOLDINGS LLC", "nodeid": 2, "owner_id": "x", "roles": ["Agent", "CorporateOwner"]},
        {"corporation": "ACME HOLDINGS LLC", "nodeid": 3, "owner_id": "y", "roles": ["CorporateOwner"]},
    ]
    assert next(l for l in run_company(fx, None)[0].links if l.kind == "company").basis == "owner"
    fx["prov_company"][1]["roles"] = ["Lessee"]
    assert next(l for l in run_company(fx, None)[0].links if l.kind == "company").basis == "unverified"
    fx["prov_company"][1]["roles"] = ["Agent"]
    assert next(l for l in run_company(fx, None)[0].links if l.kind == "company").basis == "mixed"


def test_tables_from_different_builds_are_flagged():
    fx = splink_case()
    for r in fx["prov_splink"]:
        r["built_at"] = "2026-12-26T09:21:13-05:00"
    assert run(fx)[0].builds_differ is False
    fx["prov_deeds"][0]["built_at"] = "2026-12-20T09:00:00-05:00"
    assert run(fx)[0].builds_differ is True


def test_nicknames_and_typos_count_as_the_same_person_at_one_address():
    from watchline.pr.collectors.provenance import same_person_name
    assert same_person_name("DOUG PETERSON", "DOUGLAS PETERSON") and same_person_name("JOSEPH CAFIERO", "JOSEPH A CAFIERO")
    assert same_person_name("AARON GRAF", "AARON GRAFF") and not same_person_name("DOUG PETERSON", "DOUG PETERS")
    assert not same_person_name("DOUG PETERSON", "DAVID PETERSON") and not same_person_name("PAT OWNER", "PAT")
