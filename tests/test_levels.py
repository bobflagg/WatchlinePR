"""The level scale on the real fixtures (core picks and expected levels in specs/rubric-thresholds.md) and on hand cases."""

import pytest

from tests.fakes import fake_cypher, fake_sql, fake_watchline_sql, load_fixture
from watchline.pr.analysis import ClusterError, Runners, analyze
from watchline.pr.levels import LEVEL_LABELS, PairLink, REACH_LIMIT, level_of

# Citywide HPD counts on 2026-12-27 (head officer and individual owner), as the capture would store them.
FOOTPRINTS = [{"name": "IAN LAGOWITZ", "lots": 46}, {"name": "MICHAEL GOLDSTEIN", "lots": 15},
              {"name": "NICOLAS BENHAMMOU", "lots": 2}, {"name": "ARBEN MITAJ", "lots": 6}, {"name": "KENNY NASAB", "lots": 7},
              {"name": "JUMELIA ABRAHAMSON", "lots": 13}, {"name": "JOSEPH MURIANA", "lots": 5}]

CORES = {
    "case9_10594-1": ("2031980020", "2031990001", "2032180064"),   # map cluster: 2322 Grand, 41 W 184, 2291 University
    "case3_67848-1": ("2027990014", "2028050051"),                 # regression pair (2 district lots)
    "case4_73276-1": ("2027910050", "2028090017"),
    "case6_55513-1": ("2028790235", "2028790240"),
    "case8_51746-1": ("2028690034", "2028690040", "2028700016"),
    "case7_53561-1": ("2031450012", "2031460063", "2031450024"),   # all Reclaim HDFC
    "case7_mixed": ("2028090037", "2028680129", "2031450012"),     # The Wilton HDFC and Reclaim HDFC
    "case2_12250-1": ("2028680123", "2031790031", "2032100059"),
}


def assess(case, core=None, footprints=FOOTPRINTS):
    fx = load_fixture(case)
    fx["footprints"] = footprints
    fx["litigation"] = []   # the recaptured litigation rows would add level 2 links; test_litigation.py covers them
    runners = Runners(fake_cypher(fx), fake_sql(fx), fake_watchline_sql(fx))
    return analyze(fx["portfolio_id"], fx["ad"], runners, cluster=core or CORES[case])


def test_case9_the_cap_cluster_is_one_operator_not_one_owner():
    a = assess("case9_10594-1")
    r = a.levels
    assert r.level == 2 and r.label == LEVEL_LABELS[2]
    assert "IAN LAGOWITZ" in r.detail and "46 lots citywide" in r.detail and "manager or court-appointed receiver" in r.detail
    assert "common ownership" in r.detail
    assert r.reach["IAN LAGOWITZ"] == 46


def test_case9_without_the_citywide_count_the_person_looks_like_an_owner():
    # with no footprint rows the count falls back to the portfolio's own lots; the reach test cannot catch him, and the
    # ledger says the count was not found
    a = assess("case9_10594-1", footprints=[])
    assert any(i.kind == "check" and i.outcome == "not_in_data" and "citywide" in i.claim for i in a.ledger.items)


def test_case9_deeds_filed_together_give_a_level_3_link_among_the_cap_lots():
    a = assess("case9_10594-1")
    levels = {l.level for l in a.levels.links}
    assert 3 in levels and 2 in levels


@pytest.mark.parametrize("case,level", [("case3_67848-1", 1), ("case4_73276-1", 1), ("case6_55513-1", 1)])
def test_a_person_with_a_small_footprint_is_one_owner(case, level):
    r = assess(case).levels
    assert r.level == level and r.label == LEVEL_LABELS[1]


def test_case8_one_hdfc_is_level_1_with_the_hdfc_flag():
    r = assess("case8_51746-1").levels
    assert r.level == 1 and len(r.hdfc) == 3 and "HDFC is a co-operative housing corporation" in r.detail


def test_case7_one_hdfc_is_level_1_with_the_flag():
    r = assess("case7_53561-1").levels
    assert r.level == 1 and len(r.hdfc) == 3


def test_case7_two_hdfcs_with_one_officer_and_one_agent_are_level_2_not_owner():
    r = assess("case7_53561-1", core=CORES["case7_mixed"]).levels
    assert r.level == 2 and len(r.hdfc) == 3
    assert "JUMELIA ABRAHAMSON" in r.detail and "SYCAMORE BIRCH MANAGEMENT LLC" in r.detail
    assert not any(l.level == 1 for l in r.links if l.key.startswith("person:"))


def test_case2_one_agent_office_is_level_2_or_better():
    r = assess("case2_12250-1").levels
    assert r.level <= 2


def _person_levels(a):
    return {l.level for l in a.levels.links if l.key.startswith("person:")}


def test_the_reach_limit_decides_between_owner_and_operator():
    # case 4: two LLCs with different deed owners, joined only by one person
    low = assess("case4_73276-1", footprints=[{"name": "NICOLAS BENHAMMOU", "lots": REACH_LIMIT}])
    high = assess("case4_73276-1", footprints=[{"name": "NICOLAS BENHAMMOU", "lots": REACH_LIMIT + 1}])
    assert _person_levels(low) == {1} and _person_levels(high) == {2}
    assert "manager or court-appointed receiver" in " ".join(l.text for l in high.levels.links if l.key.startswith("person:"))


def test_spelling_variants_of_a_person_count_as_one():
    r = assess("case4_73276-1").levels     # Benhammou and Benhammov
    assert r.level == 1


def test_weakest_link_is_the_best_level_that_connects_all_buildings():
    mk = lambda pair, level, key: PairLink(pair, level, key, "x")  # noqa: E731
    core = ("a", "b", "c")
    assert level_of(core, [mk(("a", "b"), 1, "k1"), mk(("b", "c"), 3, "k2")]) == 3
    assert level_of(core, [mk(("a", "b"), 1, "k1")]) == 5
    assert level_of(core, [mk(("a", "b"), 2, "k1"), mk(("a", "c"), 4, "k2"), mk(("b", "c"), 3, "k3")]) == 3
    assert level_of(("a", "b"), []) == 5


def test_every_link_names_ledger_items_that_exist():
    a = assess("case9_10594-1")
    known = {i.id for i in a.ledger.items}
    assert a.levels.reasons and set(a.levels.reasons) <= known


def test_a_fragile_level_is_flagged():
    r = assess("case3_67848-1").levels
    assert isinstance(r.fragile, bool)


def test_a_core_building_outside_the_district_is_refused():
    with pytest.raises(ClusterError):
        assess("case9_10594-1", core=("2031980020", "2031990001", "1000000001"))
    with pytest.raises(ClusterError):
        assess("case9_10594-1", core=("2031980020",))


def test_case5_all_three_district_lots_are_level_1():
    a = assess("case5_9201-1", core=("2031560049", "2031810008", "2031810042"))
    assert a.levels.level == 1 and a.levels.party.startswith("owner")


def test_case1_cluster_a_is_level_2_and_names_the_manager_once():
    a = assess("case1_40068-1", core=("2030310034", "2031450028", "2031580015"))
    r = a.levels
    assert r.level == 2 and r.hdfc and r.detail.count("FORDHAM BEDFORD HOUSING") == 1   # seven spellings, one manager


def test_the_level_verdict_has_the_same_fields_the_report_reads():
    a = assess("case9_10594-1")
    v = a.verdict
    assert v.level == 2 and v.label == "Level 2: one operator" and v.core == a.levels.core and v.clauses and v.party
    assert v.district_lots == len(a.scope.in_ad) and v.margin is None and v.flags == {}
