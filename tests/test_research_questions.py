"""Research questions and the research budget (specs/research-agent.md): pure code, no model and no web."""

from tests.test_levels import CORES, assess
from watchline.pr.research_budget import Budget
from watchline.pr.research_questions import ALIAS, BEHIND, OPERATOR, RECEIVER, VERIFY, build_questions


def test_case9_asks_about_the_large_footprint_person_first_then_the_receiver_question():
    a = assess("case9_10594-1")
    qs = build_questions(a)
    assert qs[0].kind == OPERATOR and qs[0].entities == ("IAN LAGOWITZ",) and qs[0].capacity == "operator"
    assert qs[0].text.startswith("Is IAN LAGOWITZ an owner, a manager or a court-appointed receiver for ")
    assert any(q.kind == RECEIVER and q.capacity == "receiver" for q in qs)
    assert len({q.id for q in qs}) == len(qs) and len(qs) <= 12
    addresses = {lot.address for lot in a.portfolio.lots if lot.bbl in CORES["case9_10594-1"]}
    assert all(addr in qs[0].text for addr in addresses)


def test_business_addresses_ride_in_their_own_field_and_never_in_the_question_text():
    a = assess("case9_10594-1")
    qs = build_questions(a)
    private = {addr for addrs in a.hpd.addresses.values() for addr in addrs}
    assert private and not any(addr in q.text for q in qs for addr in private)
    assert any(q.addresses for q in qs)          # the agent may search with them (Bob, 2026-12-28)


def test_a_level_1_cluster_asks_no_operator_question():
    a = assess("case3_67848-1")
    assert a.levels.level == 1 and not [q for q in build_questions(a) if q.kind == OPERATOR]


def test_leads_become_verify_questions_last_and_receiver_leads_say_receiver():
    a = assess("case9_10594-1")
    leads = ({"entity": "Pat Rivera", "claim": "was appointed receiver of 2322 Grand", "source": "a colleague's note"},)
    from watchline.pr.analysis import Analysis  # noqa: F401  (the analysis itself is unchanged by build_questions)
    qs = build_questions(a, leads)
    assert qs[-1].kind == VERIFY and qs[-1].capacity == "receiver" and "PAT RIVERA" in qs[-1].entities[0]
    assert "court order or an official record" in qs[-1].text


def test_kinds_are_known():
    for case in ("case9_10594-1", "case8_51746-1", "case6_55513-1"):
        assert {q.kind for q in build_questions(assess(case))} <= {OPERATOR, RECEIVER, ALIAS, BEHIND, VERIFY}


def test_the_budget_stops_at_each_cap_and_says_why():
    b = Budget(max_searches=2, max_fetches=1, max_tokens=100)
    assert b.spend_search() and b.spend_search() and not b.spend_search()
    assert b.spend_fetch() and not b.spend_fetch() and b.spent_out() == "the search and fetch caps were reached"
    b = Budget()
    b.add_tokens(300_000)
    assert not b.spend_search() and b.spent_out() == "the token ceiling was reached"


def test_an_allowance_is_capped_per_question_and_unused_calls_stay_in_the_run():
    b = Budget()
    first = b.allowance(3, 5)
    assert [first.search() for _ in range(4)] == [True, True, True, False] and [first.fetch() for _ in range(6)].count(True) == 5
    assert (b.searches, b.fetches) == (3, 5)
    second = b.allowance(3, 5)                       # what the first question did not use is still there
    assert second.searches == 3 and b.searches_left == 9
    tight = Budget(max_searches=1).allowance(3, 5)   # a question never gets more than the run has left
    assert tight.searches == 1


def test_the_summary_line():
    b = Budget()
    b.spend_search(); b.spend_fetch(); b.add_tokens(212_000)
    assert b.summary() == "1 of 12 searches, 1 of 20 fetches, 212,000 of 300,000 tokens"


def test_case2_asks_who_operates_the_shared_agent_office_without_the_office_address_in_the_text():
    a = assess("case2_12250-1")
    qs = build_questions(a)
    office = [q for q in qs if q.kind == OPERATOR and q.text.startswith("Who operates the managing agent office")]
    assert office and office[0].capacity == "operator" and office[0].addresses
    assert not any(addr in office[0].text for addr in office[0].addresses)
    assert office[0].addresses[-1].upper() in {x.upper() for x in a.hpd.agent_offices}


def test_head_officer_questions_name_the_company_and_its_officers_and_stop_at_three():
    a = assess("case2_12250-1")
    behind = [q for q in build_questions(a) if q.kind == BEHIND and " as its officer" in q.text]
    assert behind and len(behind) <= 3 and all(q.entities[0] in q.text and len(q.entities) >= 2 for q in behind)
