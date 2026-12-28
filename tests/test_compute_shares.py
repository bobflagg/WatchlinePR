"""compute_shares on the real fixtures. Expected numbers were checked by hand against the HPD and deed rows
and agree with specs/test-cases.md (Case 1: 57 district lots; Case 2: Maiguzo 3 of 8; Cases 7 and 8: HDFCs)."""

import pytest

from tests.fakes import fake_cypher, load_fixture
from tests.test_deeds_hpd import run_all
from watchline.pr.collectors.address_hubs import collect_address_hubs
from watchline.pr.collectors.compute_shares import compute_shares, related_names
from watchline.pr.collectors.resolve_entities import resolve_entities


def shares(case):
    fx = load_fixture(case)
    portfolio, scope, deeds, hpd, ledger = run_all(fx)
    resolved = resolve_entities(portfolio, scope, deeds, hpd, collect_address_hubs(fake_cypher(fx), portfolio, scope, ledger), ledger)
    return compute_shares(portfolio, scope, deeds, hpd, resolved, ledger), ledger


@pytest.mark.parametrize("a,b,expected", [
    ("UNITED NEIGHBORS", "UNITED NEIGHBORS HOUSING DEVELOPMENT FUND CO INC", True),
    ("CRESTON HILLS 26 LLC", "CRESTON HILLS PLACE 26 LLC", True),
    ("NEW FORDHAM HDFC", "NEW FORHAM HOUSING DEVELOPMENT FUND CORPORATION", True),   # a typo on the deed
    ("2172 ANTHONY AVE HDFC", "2172 ANTHONY AVENUEHOUSING DEVEL FUND CORP", True),
    ("100 EAST 182ND ST HDFC", "100E 182ND STREET HOUSING DEVELOPMENT FUND CO INC", True),
    ("TWO WALTONS HDFC", "NEW WALTON AVE HOUSING DEVELOP FUND CORP", False),          # different corporations (Bob, Case 1)
    ("UNITED NEIGHBORS", "NEW FORDHAM HDFC", False),
    ("HDFC", "HOUSING DEVELOPMENT FUND CORP", False),                                # nothing but filler words
])
def test_related_names(a, b, expected):
    assert related_names(a, b) is expected


def test_case1_the_network_and_its_flags():
    sh, ledger = shares("case1_40068-1")
    assert sh.n == 57 and len(sh.entities) == 23 and sh.entities[0].name == "UNITED NEIGHBORS" and sh.entities[0].count == 10
    assert {k: len(v) for k, v in sh.owner_types.items()} == {"hdfc": 52, "llc": 3, "hdfc_plus_llc": 1, "public": 1}
    assert round(sh.network_share, 3) == round(53 / 57, 3)
    assert {k: len(v) for k, v in sh.flags.items()} == {"llc": 3, "hdfc_plus_llc": 1}
    assert sh.principals[0].name == "HENG LY" and sh.principals[0].count == 57
    assert sh.agents[0].name.startswith("FORDHAM BEDFORD HOUSING") and sh.agents[0].count == 55  # spelling variants are one agent
    assert sh.agent_offices[0].name.startswith("2751 GRAND CONCOURSE") and sh.agent_offices[0].count == 55


def test_case1_outside_owners_are_the_ones_bob_reviewed():
    sh, _ = shares("case1_40068-1")
    streets = {f.owners[0] for f in sh.outside}
    assert "NEW WALTON AVE HOUSING DEVELOP FUND CORP" in streets and "RENEWAL HOUSING DEV/ETC" in streets
    assert "CITY OF NEW YORK" in streets
    assert len(sh.outside) == 5 and sh.outside_share < 0.20   # below the 20% pause trigger


def test_case2_no_single_owner_but_one_agent_office():
    sh, _ = shares("case2_12250-1")
    assert sh.n == 8 and len(sh.entities) == 7 and sh.entities[0].count == 2
    assert sh.principals[0].name == "ISSAKA MAIGUZO" and sh.principals[0].count == 3  # Maguizo and Maiguzo merged
    assert sh.agent_offices[0].count == 8 and sh.agent_offices[0].name.startswith("174 EAST 206TH")
    assert sh.network_share == 0 and sh.owner_types == {"llc": tuple(sh.owner_types["llc"])} and len(sh.owner_types["llc"]) == 8


@pytest.mark.parametrize("case,person,count,n", [
    ("case3_67848-1", "MICHAEL GOLDSTEIN", 2, 2),
    ("case4_73276-1", "NICOLAS BENHAMMOU", 2, 2),      # Benhammou and Benhammov counted as one person
    ("case5_9201-1", "ARBEN MITAJ", 3, 3),
    ("case6_55513-1", "KENNY NASAB", 2, 2),
    ("case7_53561-1", "JUMELIA ABRAHAMSON", 10, 10),
    ("case8_51746-1", "JOSEPH MURIANA", 4, 4),
])
def test_named_person_covers_the_district(case, person, count, n):
    sh, _ = shares(case)
    assert sh.n == n and sh.principals[0].name == person and sh.principals[0].count == count and sh.principals[0].share == 1.0


def test_case3_one_owner_entity_holds_both_district_lots():
    sh, _ = shares("case3_67848-1")
    assert [(e.name, e.count) for e in sh.entities] == [("34 LYNCREST LLC", 2)]


def test_cases_7_and_8_hdfc_shares():
    sh7, _ = shares("case7_53561-1")
    assert [(e.name, e.count) for e in sh7.entities] == [("RECLAIM HDFC", 8), ("THE WILTON HDFC", 2)]
    assert sh7.network_share == 1.0 and sh7.agents[0].name == "SYCAMORE BIRCH MANAGEMENT LLC" and sh7.agents[0].count == 10
    sh8, _ = shares("case8_51746-1")
    assert [(e.name, e.count) for e in sh8.entities] == [("RECLAIM ROUND II HDFC", 4)] and sh8.entity_types["RECLAIM ROUND II HDFC"] == "hdfc"
    assert sh8.agents[0].count == 4 and sh8.outside == ()


def test_a_lot_with_no_hpd_owner_is_not_called_outside():
    sh, _ = shares("case4_73276-1")
    assert sh.outside == () and sh.outside_unchecked == ("2028090017",)


@pytest.mark.parametrize("case", ["case1_40068-1", "case2_12250-1", "case5_9201-1", "case7_53561-1", "case8_51746-1"])
def test_share_items_stay_in_the_district_and_cite_real_items(case):
    sh, ledger = shares(case)
    items = [i for i in ledger.items if i.kind == "share"]
    assert items and all(i.tier == "none" and i.lots == i.in_ad and set(i.lots) <= set(sh.district_lots) for i in items)
    known = {i.id for i in ledger.items}
    assert all(set(i.supports) <= known for i in items)
    assert any("district lots" in i.claim for i in items)


def test_manager_spellings_merge_only_with_a_shared_address():
    from watchline.pr.collectors.resolve_entities import similar_managers
    assert similar_managers("FORDHAM BEDFORD HOUSING CORP", "FORDHAM BEDFORD HOUSING CORPORATION")
    assert similar_managers("FORDHAM BEDFORD HOUSING CORP", "FORDHAM BEDGORD HOUSING CORP")
    assert similar_managers("CAM PROPERTY MANAGEMENT", "CAM PROPERTY MGMT")
    assert not similar_managers("2180 WALTON LLC", "2180 WALTON LLC")            # identical is not a variant
    assert not similar_managers("100 MAIN STREET LLC", "101 MAIN STREET LLC")    # numbers must match
    assert not similar_managers("ESTATE REALTY GROUP INC", "SYCAMORE BIRCH MANAGEMENT LLC")


def test_case1_manager_variants_are_one_manager_with_a_ledger_merge():
    fx = load_fixture("case1_40068-1")
    portfolio, scope, deeds, hpd, ledger = run_all(fx)
    hubs = collect_address_hubs(fake_cypher(fx), portfolio, scope, ledger)
    resolved = resolve_entities(portfolio, scope, deeds, hpd, hubs, ledger)
    fordham = {n for n in hpd.manager_side if n.startswith("FORDHAM BEDFORD")}
    assert len(fordham) >= 5 and len({resolved.canonical[n] for n in fordham}) == 1
    assert resolved.canonical["IBSAM MARTINEZ"] != resolved.canonical.get("SAM MARTINEZ", "x") or "SAM MARTINEZ" not in hpd.manager_side
    assert any("FORDHAM BEDFORD" in c.claim for c in ledger.items if c.kind == "merge")
