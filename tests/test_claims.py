"""The claim validator (specs/research-phase.md): a researched claim must be on its page, name the entity, and be judged supported."""

import json

from watchline.pr.claims import Claim, source_class, validate_claims
from watchline.pr.ledger import Ledger

URL = "https://www.nycourts.gov/case/1"
PAGE = "The Court appoints   Pat Rivera as receiver of the premises at 5 Main Street, Bronx, effective June 1, 2025."
PASSAGE = "appoints Pat Rivera as receiver of the premises"


def claim(**kw):
    base = dict(entity="Pat Rivera", text="Pat Rivera was appointed receiver", url=URL, retrieved="2026-12-28", passage=PASSAGE, capacity="receiver")
    return Claim(**{**base, **kw})


def llm_says(verdict, calls=None):
    def run(system, user):
        if calls is not None:
            calls.append(user)
        return json.dumps({"verdict": verdict, "reason": "ok"})
    return run


def test_source_classes():
    assert source_class("https://www.courtlistener.com/docket/1/x/") == "archive" and source_class("https://courtlistener.com.evil.com/x") == "other"
    assert source_class("https://iapps.courts.state.ny.us/x") == "other"
    assert source_class("https://www.nycourts.gov/a") == source_class("https://data.cityofnewyork.us/x") == "official"
    assert source_class("https://nyc.gov.evil.com/a") == "other" and source_class("https://evilnyc.gov/a") == "other"
    assert source_class("http://www.nycourts.gov/a") == "invalid" and source_class("nycourts.gov") == "invalid"


def test_a_supported_claim_becomes_a_lead_item_and_sets_no_level():
    led = Ledger()
    [r] = validate_claims([claim()], {URL: PAGE}, llm_says("supported"), led)
    item = led.get(r.item_id)
    assert r.verdict == "supported" and item.kind == "lead" and item.made_by == "llm" and item.level is None
    assert item.capacity == "receiver" and item.entities == ("Pat Rivera",) and "official site" in item.source and "2026-12-28" in item.source


def test_a_passage_that_is_not_on_the_page_is_rejected_without_asking_the_model():
    led, calls = Ledger(), []
    [r] = validate_claims([claim(passage="appoints Sam Jones as receiver of the premises")], {URL: PAGE}, llm_says("supported", calls), led)
    assert r.verdict == "unsupported" and "not on the page" in r.reason and not calls
    assert led.get(r.item_id).kind == "rejected" and "Not used" in led.get(r.item_id).claim


def test_an_unfetched_page_a_long_passage_and_an_unnamed_entity_are_rejected():
    ok = llm_says("supported")
    assert "not fetched" in validate_claims([claim()], {}, ok, Ledger())[0].reason
    assert "too long" in validate_claims([claim(passage="x" * 501)], {URL: PAGE}, ok, Ledger())[0].reason
    assert "does not name them" in validate_claims([claim(entity="Lee Chan")], {URL: PAGE}, ok, Ledger())[0].reason


def test_whitespace_and_curly_quotes_do_not_matter():
    r = validate_claims([claim(passage="The Court appoints Pat Rivera as receiver")], {URL: PAGE}, llm_says("supported"), Ledger())[0]
    assert r.verdict == "supported"


def test_the_judge_can_reject_or_leave_unresolved_and_unreadable_answers_are_not_support():
    for verdict in ("unsupported", "unresolved"):
        led = Ledger()
        [r] = validate_claims([claim()], {URL: PAGE}, llm_says(verdict), led)
        assert r.verdict == verdict and led.get(r.item_id).kind == "rejected"
    [r] = validate_claims([claim()], {URL: PAGE}, lambda s, u: "I think so", Ledger())
    assert r.verdict == "unresolved" and "could not be read" in r.reason


def test_without_a_model_nothing_is_accepted():
    led = Ledger()
    [r] = validate_claims([claim()], {URL: PAGE}, None, led)
    assert r.verdict == "unresolved" and not [i for i in led.items if i.kind == "lead"]


def test_an_http_source_is_invalid():
    [r] = validate_claims([claim(url="http://www.nycourts.gov/case/1")], {"http://www.nycourts.gov/case/1": PAGE}, llm_says("supported"), Ledger())
    assert r.source_class == "invalid" and r.verdict == "unsupported"


def test_a_claim_may_not_state_an_address_the_agent_searched_with_and_saved_text_is_redacted():
    from watchline.pr.claims import redact
    led = Ledger()
    [r] = validate_claims([claim(text="Pat Rivera lives at 12 Oak Street and was appointed receiver")], {URL: PAGE}, llm_says("supported"), led,
                          private=("12 OAK STREET",))
    assert r.verdict == "unsupported" and "states an address" in r.reason and "12 Oak" not in led.get(r.item_id).claim
    assert redact("filed at 12 oak street, Bronx", ("12 OAK STREET",)) == "filed at [address], Bronx"
    [ok] = validate_claims([claim()], {URL: PAGE}, llm_says("supported"), Ledger(), private=("12 OAK STREET",))
    assert ok.verdict == "supported"


def test_the_entity_may_be_named_in_the_text_just_before_the_passage_and_the_judge_sees_that_text():
    page = "The Court appoints Trigild IVL, acting through Pat Rivera, as receiver. " + "x " * 60 + "The same order sets the receiver's bond for the building."
    c = claim(entity="Trigild IVL", passage="The same order sets the receiver's bond for the building", text="Trigild IVL is the receiver")
    calls = []
    [r] = validate_claims([c], {URL: page}, llm_says("supported", calls), Ledger())
    assert r.verdict == "supported" and "Text just before the passage:" in calls[0] and "Trigild IVL" in calls[0]
    far = "The Court appoints Trigild IVL as receiver. " + "x " * 400 + "The same order sets the receiver's bond for the building."
    [r] = validate_claims([c], {URL: far}, llm_says("supported"), Ledger())
    assert r.verdict == "unsupported" and "does not name them" in r.reason
    other = "The Court appoints Sam Jones as receiver. The same order sets the receiver's bond for the building."
    [r] = validate_claims([c], {URL: other}, llm_says("supported"), Ledger())
    assert r.verdict == "unsupported"


def test_a_court_docket_copy_is_a_lead_that_keeps_the_receiver_label_and_can_ask_the_court_order_pause():
    from watchline.pr.research_run import is_order_lead
    url = "https://www.courtlistener.com/docket/1/fannie-mae-v-cap/"
    led = Ledger()
    [r] = validate_claims([claim(url=url)], {url: PAGE}, llm_says("supported"), led)
    item = led.get(r.item_id)
    assert r.source_class == "archive" and "a court record archive" in item.source and item.capacity == "receiver" and is_order_lead(item)


def test_the_lead_line_is_written_by_code_and_stands_alone():
    led = Ledger()
    [r] = validate_claims([claim(text="the same order covers them")], {URL: PAGE}, llm_says("supported"), led)
    line = led.get(r.item_id).claim
    assert line.startswith("Pat Rivera is named as a court-appointed receiver or administrator in this passage from ") and PASSAGE in line
    assert "same order" not in line


def test_an_address_in_the_quoted_passage_is_redacted_from_the_lead_line():
    led = Ledger()
    page = PAGE + " Pat Rivera of 12 Oak Street"
    passage = "Pat Rivera of 12 Oak Street"
    [r] = validate_claims([claim(text="", passage=passage)], {URL: page}, llm_says("supported"), led, private=("12 Oak Street",))
    assert "12 Oak" not in led.get(r.item_id).claim and "[address]" in led.get(r.item_id).claim


def test_one_passage_naming_two_parties_makes_one_lead_with_both_names():
    led = Ledger()
    page = "The Court appoints Pat Rivera, acting through its principal Sam Lee, as receiver of the premises at 5 Main Street."
    passage = "appoints Pat Rivera, acting through its principal Sam Lee, as receiver of the premises"
    rs = validate_claims([claim(passage=passage), claim(entity="Sam Lee", passage=passage)], {URL: page}, llm_says("supported"), led)
    leads = [i for i in led.items if i.kind == "lead"]
    assert len(leads) == 1 and rs[0].item_id == rs[1].item_id and leads[0].entities == ("Pat Rivera", "Sam Lee")
    assert leads[0].claim.startswith("Pat Rivera and Sam Lee are named as a court-appointed receiver or administrator in this passage from ")


def test_other_street_addresses_in_a_quoted_passage_are_scrubbed_but_the_core_buildings_stay():
    from watchline.pr.claims import scrub
    text = "Alex Gazivoda Officer 4419 THIRD AVE 4C BRONX, NY, 10457; the receiver, with an address at 24 Church Street, Montclair, New Jersey 07042, manages 2322 Grand Avenue."
    out = scrub(text, keep=("2322 GRAND AVENUE",))
    assert "4419" not in out and "Church" not in out and "Montclair" not in out and out.count("[address]") == 2
    assert "2322 Grand Avenue" in out and "Alex Gazivoda Officer" in out


def test_a_rejected_item_does_not_carry_a_persons_address_from_the_page():
    led = Ledger()
    page = "Pat Rivera Officer 4419 THIRD AVE 4C BRONX, NY, 10457"
    [r] = validate_claims([claim(passage=page)], {URL: page}, llm_says("unresolved"), led)
    assert "4419" not in led.get(r.item_id).claim and "[address]" in led.get(r.item_id).claim
