"""LEGACY: the whole-portfolio verdict (runs without --cluster). The level scale is tested in test_levels.py and test_level_pauses.py.

The rubric node on the eight real fixtures (verdicts agreed with Bob in specs/test-cases.md) and on small hand cases."""

import pytest

from tests.fakes import fake_cypher, fake_sql, fake_watchline_sql, load_fixture
from tests.test_deeds_hpd import run_all
from watchline.pr.collectors.acris_links import collect_acris_links
from watchline.pr.collectors.address_hubs import collect_address_hubs
from watchline.pr.collectors.deed_groups import collect_deed_groups
from watchline.pr.collectors.compute_shares import compute_shares
from watchline.pr.collectors.provenance import collect_provenance
from watchline.pr.collectors.resolve_entities import resolve_entities
from watchline.pr.rubric import (CANT_TELL, HDFC_CAVEAT, LABELS, MOSTLY_HDFC, NETWORK, ONE_HDFC, ONE_OPERATION, ONE_OWNER,
                                 SEVERAL, rubric)


def judge(case):
    fx = load_fixture(case)
    portfolio, scope, deeds, hpd, ledger = run_all(fx)
    hubs = collect_address_hubs(fake_cypher(fx), portfolio, scope, ledger)
    resolved = resolve_entities(portfolio, scope, deeds, hpd, hubs, ledger)
    shares = compute_shares(portfolio, scope, deeds, hpd, resolved, ledger)
    acris = collect_acris_links(fake_sql(fx), portfolio, scope, ledger)
    prov = collect_provenance(fake_watchline_sql(fx), portfolio, scope, ledger)
    groups = collect_deed_groups(scope, deeds, resolved, ledger)
    return rubric(scope, shares, hubs, acris, prov, resolved, ledger, groups), ledger


@pytest.mark.parametrize("case,label", [
    ("case1_40068-1", NETWORK),
    ("case2_12250-1", ONE_OPERATION),
    ("case3_67848-1", ONE_OWNER),     # the small-district exception: 2 lots, one clean owner
    ("case4_73276-1", ONE_OWNER),
    ("case5_9201-1", ONE_OWNER),
    ("case6_55513-1", ONE_OWNER),
    ("case7_53561-1", MOSTLY_HDFC),
    ("case8_51746-1", ONE_HDFC),
])
def test_the_agreed_verdict_for_each_case(case, label):
    verdict, ledger = judge(case)
    assert verdict.label == label and verdict.label in LABELS
    known = {i.id for i in ledger.items}
    assert verdict.reasons and set(verdict.reasons) <= known


def test_case7_sits_on_the_80_percent_boundary():
    verdict, _ = judge("case7_53561-1")
    assert verdict.margin == 0 and verdict.district_lots == 10
    assert "RECLAIM HDFC holds 8 of the 10 lots" in verdict.detail and "THE WILTON HDFC (2)" in verdict.detail
    assert "JUMELIA ABRAHAMSON" in verdict.detail and "SYCAMORE BIRCH MANAGEMENT LLC" in verdict.detail
    assert HDFC_CAVEAT in verdict.detail
    assert "owner" not in verdict.label.replace("one owner", "")  # the label keeps the word HDFC, never "owner"


def test_case8_every_district_lot_one_hdfc():
    verdict, _ = judge("case8_51746-1")
    assert "all 4 lots" in verdict.detail and "RECLAIM ROUND II HDFC" in verdict.detail and HDFC_CAVEAT in verdict.detail
    assert verdict.margin == 20


def test_case1_network_run_from_one_office_with_llc_flags():
    verdict, _ = judge("case1_40068-1")
    assert "93%" in verdict.detail and "23 owner entities" in verdict.detail and "run from one office" in verdict.detail
    assert {k: len(v) for k, v in verdict.flags.items()} == {"llc": 3, "hdfc_plus_llc": 1}
    assert "3 LLC lots" in verdict.detail and "1 HDFC-plus-LLC lot." in verdict.detail
    assert 40 < verdict.margin < 45


def test_case2_needs_the_second_signal_and_names_it():
    verdict, _ = judge("case2_12250-1")
    assert "All 8 lots" in verdict.detail and "borrowers" in verdict.detail and verdict.signals
    assert "No single owner is established" in verdict.detail
    assert "owned by" not in verdict.detail


def test_case2_without_the_signal_is_cant_tell(monkeypatch):
    import watchline.pr.rubric as r
    monkeypatch.setattr(r, "_signals", lambda *a: ([], []))
    verdict, _ = judge("case2_12250-1")
    assert verdict.label == CANT_TELL and any("no second independent signal" in n for n in verdict.notes)


def test_case4_one_person_through_separate_companies():
    verdict, _ = judge("case4_73276-1")
    assert "NICOLAS BENHAMMOU" in verdict.detail and "separate companies" in verdict.detail


def test_details_carry_no_street_addresses():
    for case in ("case2_12250-1", "case4_73276-1", "case6_55513-1", "case1_40068-1"):
        verdict, _ = judge(case)
        text = verdict.detail.upper()
        assert not any(w in text for w in ("BRONX", "BROOKLYN", "GREAT NECK", " STREET", " AVENUE"))


def test_a_single_district_lot_is_cant_tell_unless_clean():
    # a lone HDFC lot is not a clean single owner (an HDFC carries a negative flag)
    import dataclasses
    from watchline.pr.rubric import rubric as rb
    fx = load_fixture("case8_51746-1")
    portfolio, scope, deeds, hpd, ledger = run_all(fx)
    hubs = collect_address_hubs(fake_cypher(fx), portfolio, scope, ledger)
    resolved = resolve_entities(portfolio, scope, deeds, hpd, hubs, ledger)
    shares = compute_shares(portfolio, scope, deeds, hpd, resolved, ledger)
    small = dataclasses.replace(scope, in_ad=scope.in_ad[:2])
    shares2 = compute_shares(portfolio, small, deeds, hpd, resolved, ledger)
    prov = collect_provenance(fake_watchline_sql(fx), portfolio, small, ledger)
    v = rb(small, shares2, hubs, (), prov, resolved, ledger)
    assert v.label == CANT_TELL and "too few" in v.detail


def test_case9_one_officer_but_three_owner_groups():
    """10594-1: Lagowitz is head officer on 9 of 9 lots (a court-appointed receiver, per a colleague), but the deeds split
    the lots into CAP, MF Blue Valley and ESOR groups. Run `scripts/capture_fixtures.py case9_10594-1` first."""
    import os
    if not os.path.exists("tests/fixtures/case9_10594-1.json"):
        pytest.skip("fixture not captured yet")
    verdict, _ = judge("case9_10594-1")
    assert verdict.label == SEVERAL
    assert "3 groups" in verdict.detail and "does not show common ownership" in verdict.detail
