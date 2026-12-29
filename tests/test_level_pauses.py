"""Pause triggers for the level scale: fragile level, HDFC + LLC co-grantees, aliases, outside owners."""

from tests.test_levels import CORES, assess
from watchline.pr.pause_check import ALIAS, FRAGILE, find_level_pauses, single_points


def pauses(case, core=None):
    a = assess(case, core=core or CORES[case])
    return a, find_level_pauses(a.levels, a.shares, a.resolved, a.ledger)


def test_a_cluster_held_by_one_link_pauses_and_names_it():
    a, ps = pauses("case9_10594-1")
    weak = single_points(a.levels)
    fragile = [p for p in ps if p.trigger == FRAGILE]
    assert bool(weak) == bool(fragile)
    for p in fragile:
        assert "Without it the level would drop" in p.question and {c.effect for c in p.choices} == {"keep", "cant_tell"}


def test_a_level_with_several_independent_links_is_not_fragile():
    a, _ = pauses("case3_67848-1")
    assert a.levels.level == 1
    from watchline.pr.levels import level_of
    for k in {l.key for l in a.levels.links if l.level <= 1}:
        if level_of(a.levels.core, [l for l in a.levels.links if l.key != k]) > 1:
            assert single_points(a.levels)
            break
    else:
        assert not single_points(a.levels)


def test_pauses_carry_ledger_evidence_that_exists():
    for case in [c for c in CORES if "_" in c and c.startswith("case") and c[4].isdigit() and "mixed" not in c]:
        a, ps = pauses(case)
        known = {i.id for i in a.ledger.items}
        for p in ps:
            assert set(p.evidence) <= known and p.choices


def test_aliases_outside_the_cluster_do_not_pause():
    a, ps = pauses("case1_40068-1", ("2030310034", "2031450028", "2031580015"))
    for p in ps:
        if p.trigger == ALIAS:
            item = next(i for i in a.ledger.items if i.kind == "merge" and p.names[0] in i.claim)
            assert set(item.lots) & set(a.levels.core)


def test_answers_become_human_items_and_cant_tell_changes_the_label():
    from watchline.pr.pause_check import apply_answers, record_answer
    a = assess("case2_12250-1")
    pause = next(p for p in find_level_pauses(a.levels, a.shares, a.resolved, a.ledger) if p.trigger == FRAGILE)
    kept = record_answer(pause, 1, "fine", a.ledger, "2026-12-28")
    item = a.ledger.get(kept.item_id)
    assert item.kind == "human_answer" and item.made_by == "human" and item.supports == pause.evidence
    v = apply_answers(a.verdict, [kept])
    assert v.label == a.verdict.label and any("single link" in n for n in v.notes)
    cant = apply_answers(a.verdict, [record_answer(pause, 2, "", a.ledger)])
    assert cant.label == "Can't tell" and cant.level is None and not cant.fragile


def test_an_alias_on_a_core_building_pauses():
    import dataclasses
    from watchline.pr.collectors.resolve_entities import Proposal
    a = assess("case6_55513-1")
    names = ("KENNY NASAB", "KOUROSH NASAB")
    resolved = dataclasses.replace(a.resolved, proposals=(Proposal(names, "person", "an alias from an outside profile"),))
    a.ledger.add(kind="merge", claim="Possibly the same person, not merged (an alias from an outside profile): KENNY NASAB and KOUROSH NASAB.",
                 role="context", tier="none", source="HPD registrations", query_id="x", lots=tuple(a.levels.core))
    assert ALIAS in [p.trigger for p in find_level_pauses(a.levels, a.shares, resolved, a.ledger)]
    elsewhere = a.ledger.add(kind="merge", claim="Possibly the same person, not merged (x): AAA BBB and AAA BBC.", role="context",
                             tier="none", source="HPD registrations", query_id="x", lots=("1000010001",))
    resolved2 = dataclasses.replace(a.resolved, proposals=(Proposal(("AAA BBB", "AAA BBC"), "person", "x"),))
    assert elsewhere and ALIAS not in [p.trigger for p in find_level_pauses(a.levels, a.shares, resolved2, a.ledger)]


def test_an_outside_deed_owner_on_a_core_building_pauses():
    import dataclasses
    a = assess("case2_12250-1")
    levels = dataclasses.replace(a.levels, outside=(a.levels.core[0],))
    ps = find_level_pauses(levels, a.shares, a.resolved, a.ledger)
    assert "outside_owners" in [p.trigger for p in ps]
    assert find_level_pauses(dataclasses.replace(a.levels, outside=()), a.shares, a.resolved, a.ledger) is not None


def test_hdfc_and_llc_co_grantees_on_a_core_building_pause():
    import dataclasses
    from watchline.pr.collectors.compute_shares import FlaggedLot
    a = assess("case2_12250-1")
    flags = {"hdfc_plus_llc": (FlaggedLot(a.levels.core[0], ("X HDFC", "Y LLC")),)}
    ps = find_level_pauses(a.levels, dataclasses.replace(a.shares, flags=flags), a.resolved, a.ledger)
    assert "hdfc_plus_llc" in [p.trigger for p in ps]
    flags = {"hdfc_plus_llc": (FlaggedLot("1000010001", ("X HDFC", "Y LLC")),)}
    assert "hdfc_plus_llc" not in [p.trigger for p in find_level_pauses(a.levels, dataclasses.replace(a.shares, flags=flags), a.resolved, a.ledger)]


def test_an_unverified_receiver_claim_pauses_and_never_raises_the_level():
    from tests.fakes import fake_cypher, fake_sql, fake_watchline_sql, load_fixture
    from watchline.pr.analysis import Runners, analyze
    from tests.test_levels import FOOTPRINTS
    fx = load_fixture("case9_10594-1")
    fx["footprints"] = FOOTPRINTS
    runners = Runners(fake_cypher(fx), fake_sql(fx), fake_watchline_sql(fx))
    lead = {"entity": "Ian Lagowitz", "claim": "was named receiver in a docket", "source": "outside website"}
    base = analyze(fx["portfolio_id"], fx["ad"], runners, cluster=CORES["case9_10594-1"])
    a = analyze(fx["portfolio_id"], fx["ad"], runners, cluster=CORES["case9_10594-1"], leads=(lead,))
    assert a.levels.level == base.levels.level == 2
    item = next(i for i in a.ledger.items if i.kind == "lead")
    assert item.capacity == "receiver" and item.level is None and item.tier == "none" and item.made_by == "human"
    ps = [p for p in find_level_pauses(a.levels, a.shares, a.resolved, a.ledger) if p.trigger == "unverified_claim"]
    assert len(ps) == 1 and {c.effect for c in ps[0].choices} == {"mention", "cant_tell"}
    other = dict(lead, entity="Somebody Else")
    b = analyze(fx["portfolio_id"], fx["ad"], runners, cluster=CORES["case9_10594-1"], leads=(other,))
    assert not [p for p in find_level_pauses(b.levels, b.shares, b.resolved, b.ledger) if p.trigger == "unverified_claim"]


def test_items_a_level_rests_on_carry_level_and_capacity():
    a = assess("case9_10594-1")
    items = [a.ledger.get(i) for i in a.levels.reasons]
    assert items and all(i.level in (1, 2, 3, 4) and i.capacity for i in items)
    assert {i.capacity for i in items} <= {"owner", "operator", "financing", "record_match"}


def test_the_word_current_needs_a_current_registration_behind_it():
    from watchline.pr.report_verify import check
    a = assess("case9_10594-1")
    cur = next((i for i in a.ledger.items if i.status == "current"), None)
    old = next(i for i in a.ledger.items if i.status != "current" and i.kind == "hpd_role")
    s = {"text": "The manager is currently registered.", "cites": [old.id], "origin": "template"}
    assert any("current" in p for p in check(s, a.ledger, a.verdict))
    if cur:
        assert not any("'current'" in p for p in check({**s, "cites": [cur.id]}, a.ledger, a.verdict))


def test_a_court_record_is_asked_before_the_fragile_level_question_and_ids_run_in_order():
    from watchline.pr.pause_check import COURT
    a = assess("case2_12250-1")
    a.ledger.add(kind="lead", role="context", tier="none", made_by="llm", query_id="research", entities=("KHOMARI",), capacity="operator",
                 source="Lead, not verified: https://www.nycourts.gov/x (an official site, retrieved 2026-12-29)", claim="Khomari is named as an operator.")
    ps = find_level_pauses(a.levels, a.shares, a.resolved, a.ledger)
    assert [p.trigger for p in ps][:2] == [COURT, FRAGILE] and [p.id for p in ps] == [f"P{i}" for i in range(1, len(ps) + 1)]
