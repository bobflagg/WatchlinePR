"""LEGACY: the whole-portfolio verdict (runs without --cluster). The level scale is tested in test_levels.py and test_level_pauses.py.

pause_check on the eight real fixtures and on adjusted copies that trip each trigger."""

import dataclasses

import pytest

from tests.test_rubric import judge
from tests.fakes import fake_cypher, fake_sql, fake_watchline_sql, load_fixture
from tests.test_deeds_hpd import run_all
from watchline.pr.collectors.address_hubs import collect_address_hubs
from watchline.pr.collectors.compute_shares import FlaggedLot, compute_shares
from watchline.pr.collectors.resolve_entities import Proposal, resolve_entities
from watchline.pr.pause_check import ALIAS, HDFC_LLC, MARGIN, OUTSIDE, apply_answers, find_pauses, record_answer
from watchline.pr.rubric import CANT_TELL, MOSTLY_HDFC, ONE_HDFC, rubric
from watchline.pr.collectors.acris_links import collect_acris_links
from watchline.pr.collectors.provenance import collect_provenance


def parts(case):
    fx = load_fixture(case)
    portfolio, scope, deeds, hpd, ledger = run_all(fx)
    hubs = collect_address_hubs(fake_cypher(fx), portfolio, scope, ledger)
    resolved = resolve_entities(portfolio, scope, deeds, hpd, hubs, ledger)
    shares = compute_shares(portfolio, scope, deeds, hpd, resolved, ledger)
    acris = collect_acris_links(fake_sql(fx), portfolio, scope, ledger)
    prov = collect_provenance(fake_watchline_sql(fx), portfolio, scope, ledger)
    verdict = rubric(scope, shares, hubs, acris, prov, resolved, ledger)
    return scope, shares, hubs, acris, prov, resolved, ledger, verdict


@pytest.mark.parametrize("case,triggers", [
    ("case1_40068-1", []),               # 1 HDFC+LLC lot of 57 does not decide a 93% network; 9% outside
    ("case2_12250-1", []),
    ("case3_67848-1", []),
    ("case4_73276-1", []),
    ("case5_9201-1", []),
    ("case6_55513-1", []),
    ("case7_53561-1", [MARGIN]),         # exactly 80%: the review trigger fires (Bob, Case 7)
    ("case8_51746-1", []),
])
def test_pauses_on_the_real_cases(case, triggers):
    scope, shares, hubs, acris, prov, resolved, ledger, verdict = parts(case)
    pauses = find_pauses(verdict, shares, resolved, ledger)
    assert [p.trigger for p in pauses] == triggers


def test_case7_pause_carries_evidence_and_numbered_choices():
    scope, shares, hubs, acris, prov, resolved, ledger, verdict = parts("case7_53561-1")
    (pause,) = find_pauses(verdict, shares, resolved, ledger)
    assert pause.id == "P1" and 1 <= len(pause.evidence) <= 3 and len(pause.evidence_lines) == len(pause.evidence)
    assert [c.number for c in pause.choices] == [1, 2] and "0 points" in pause.question
    known = {i.id for i in ledger.items}
    assert set(pause.evidence) <= known


def test_answers_become_human_items_and_can_change_the_label():
    scope, shares, hubs, acris, prov, resolved, ledger, verdict = parts("case7_53561-1")
    (pause,) = find_pauses(verdict, shares, resolved, ledger)
    keep = record_answer(pause, 1, "close call is fine", ledger, "2026-12-22")
    item = ledger.get(keep.item_id)
    assert item.kind == "human_answer" and item.made_by == "human" and item.supports == pause.evidence
    assert "close call is fine" in item.claim and item.source_date == "2026-12-22"
    assert apply_answers(verdict, [keep]).label == MOSTLY_HDFC
    cant = record_answer(pause, 2, "", ledger)
    assert apply_answers(verdict, [cant]).label == CANT_TELL
    with pytest.raises(ValueError):
        record_answer(pause, 9, "", ledger)


def test_an_alias_proposal_pauses():
    scope, shares, hubs, acris, prov, resolved, ledger, verdict = parts("case6_55513-1")
    resolved = dataclasses.replace(resolved, proposals=(Proposal(("KENNY NASAB", "KOUROSH NASAB"), "person", "an alias from an outside profile"),))
    ledger.add(kind="merge", claim="Possibly the same person, not merged (an alias from an outside profile): KENNY NASAB and KOUROSH NASAB.",
               role="context", tier="none", source="HPD registrations", query_id="x")
    pauses = find_pauses(verdict, shares, resolved, ledger)
    assert [p.trigger for p in pauses] == [ALIAS] and len(pauses[0].choices) == 2


def test_twenty_percent_outside_owners_pauses():
    scope, shares, hubs, acris, prov, resolved, ledger, verdict = parts("case2_12250-1")
    outside = tuple(FlaggedLot(b, ("SOMEONE ELSE LLC",)) for b in shares.district_lots[:2])
    shares2 = dataclasses.replace(shares, outside=outside, outside_share=2 / shares.n)
    assert [p.trigger for p in find_pauses(verdict, shares2, resolved, ledger)] == [OUTSIDE]
    shares3 = dataclasses.replace(shares, outside=outside[:1], outside_share=1 / shares.n)  # 12.5%: no pause
    assert find_pauses(verdict, shares3, resolved, ledger) == []


def test_hdfc_llc_lots_that_could_tip_a_network_pause():
    scope, shares, hubs, acris, prov, resolved, ledger, verdict = parts("case1_40068-1")
    n = shares.n
    # make the HDFC+LLC lot decisive: pretend the network share is just under 50% without it
    just_under = (n * 0.5 - 0.5) / n
    shares2 = dataclasses.replace(shares, network_share=just_under)
    verdict2 = dataclasses.replace(verdict, label="Can't tell", margin=None)
    assert HDFC_LLC in [p.trigger for p in find_pauses(verdict2, shares2, resolved, ledger)]
