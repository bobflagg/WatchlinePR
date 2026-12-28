"""ACRIS shared-financing collector on a small hand-built fixture that mirrors Case 2's real pattern
(Valentine Heights LLC and Universal Heights 18 LLC as co-borrowers; one bank lending on several lots)."""

from tests.fakes import fake_cypher, fake_sql
from tests.test_deeds_hpd import fixture
from watchline.pr.collectors.acris_links import collect_acris_links
from watchline.pr.collectors.load_portfolio import load_portfolio
from watchline.pr.collectors.scope_ad import scope_ad
from watchline.pr.ledger import Ledger


def doc(doc_id, kind, date, bbls):
    return {"documentid": doc_id, "doctype": kind, "docdate": date, "docamount": 0, "bbls": list(bbls)}


def party(doc_id, kind, name):
    return {"documentid": doc_id, "partytype": kind, "name": name}


def run(extra_docs=(), extra_parties=()):
    fx = fixture()
    fx["acris_docs"] = [
        doc("D1", "MTGE", "2007-10-02", ["1", "2"]),
        doc("D2", "AGMT", "2011-03-17", ["1", "2"]),
        doc("D3", "MTGE", "2015-05-01", ["4", "5"]),
        doc("D4", "ASST", "2016-01-01", ["1", "2"]),  # an assignment: party 1 is the lender, never a borrower
        *extra_docs,
    ]
    fx["acris_parties"] = [
        party("D1", 1, "VALENTINE HEIGHTS LLC"), party("D1", 2, "NEW YORK COMMUNITY BANK"),
        party("D2", 1, "VALENTINE HEIGHTS LLC"), party("D2", 1, "UNIVERSAL HEIGHTS 18 LLC"),
        party("D2", 2, "NEW YORK COMMUNITY BANK"),
        party("D3", 1, "SOLO LLC"), party("D3", 2, "SOME BANK"),
        party("D4", 1, "NEW YORK COMMUNITY BANK"), party("D4", 2, "OTHER BANK"),
        *extra_parties,
    ]
    portfolio = load_portfolio(fake_cypher(fx), fx["portfolio_id"])
    ledger = Ledger()
    scope = scope_ad(fake_sql(fx), portfolio, fx["ad"], ledger)
    clusters = collect_acris_links(fake_sql(fx), portfolio, scope, ledger)
    return clusters, [i for i in ledger.items if i.kind == "acris_link"], scope


def test_co_borrowers_on_shared_loans_are_strong():
    clusters, items, scope = run()
    co = [i for i in items if i.tier == "strong"]
    assert len(co) == 1
    item = co[0]
    assert item.entities == ("UNIVERSAL HEIGHTS 18 LLC", "VALENTINE HEIGHTS LLC")
    assert item.lots == ("1", "2") and item.in_ad == ("1", "2") and item.role == "operation"
    assert item.source_date == "2011-03-17" and "D1" in item.source and "D2" in item.source
    assert "2007 to 2011" in item.claim and "NEW YORK COMMUNITY BANK" in item.claim  # lender named, not evidence


def test_single_borrower_on_a_multi_lot_loan_is_medium():
    _, items, _ = run()
    solo = [i for i in items if i.entities == ("SOLO LLC",)]
    assert len(solo) == 1 and solo[0].tier == "medium" and solo[0].lots == ("4", "5")


def test_assignments_do_not_make_the_lender_a_borrower():
    clusters, items, _ = run()
    assert all("NEW YORK COMMUNITY BANK" not in c.borrowers for c in clusters)
    assert not any(i.entities == ("NEW YORK COMMUNITY BANK",) for i in items)


def test_borrowers_that_meet_through_a_third_document_form_one_group():
    clusters, items, _ = run(
        extra_docs=[doc("D5", "MTGE", "2012-01-01", ["2", "3"])],
        extra_parties=[party("D5", 1, "UNIVERSAL HEIGHTS 18 LLC"), party("D5", 1, "THIRD LLC")],
    )
    big = [c for c in clusters if len(c.borrowers) == 3]
    assert len(big) == 1 and big[0].lots == ("1", "2", "3")
    strong = [i for i in items if i.tier == "strong"]
    assert len(strong) == 1 and strong[0].in_ad == ("1", "2")  # lot 3 is in another district


def test_no_shared_documents_means_no_items():
    fx = fixture()
    portfolio = load_portfolio(fake_cypher(fx), fx["portfolio_id"])
    ledger = Ledger()
    scope = scope_ad(fake_sql(fx), portfolio, fx["ad"], ledger)
    assert collect_acris_links(fake_sql(fx), portfolio, scope, ledger) == ()
    assert not [i for i in ledger.items if i.kind == "acris_link"]


# Real captures (2026-12-22), hand-checked against what the cases already show.
import pytest  # noqa: E402

from tests.fakes import load_fixture  # noqa: E402
from tests.test_deeds_hpd import run_all  # noqa: E402


def real(case):
    fx = load_fixture(case)
    portfolio, scope, _, _, ledger = run_all(fx)
    clusters = collect_acris_links(fake_sql(fx), portfolio, scope, ledger)
    return clusters, [i for i in ledger.items if i.kind == "acris_link"], scope


def test_case2_valentine_and_universal_heights_are_co_borrowers_in_the_district():
    _, items, _ = real("case2_12250-1")
    hit = [i for i in items if set(i.entities) == {"UNIVERSAL HEIGHTS 18 LLC", "VALENTINE HEIGHTS LLC"}]
    assert len(hit) == 1 and hit[0].tier == "strong" and len(hit[0].in_ad) == 2
    assert hit[0].source_date.startswith("2011")


def test_case5_pair_purchase_borrowers_2180_w_and_2183_m():
    _, items, _ = real("case5_9201-1")
    hit = [i for i in items if set(i.entities) == {"2180 W LLC", "2183 M LLC"}]
    assert len(hit) == 1 and hit[0].tier == "strong" and len(hit[0].in_ad) == 2 and hit[0].source_date.startswith("2023")


def test_case3_goldstein_companies_share_loans_and_case4_has_none():
    _, items, _ = real("case3_67848-1")
    assert len(items) == 1 and items[0].tier == "strong" and len(items[0].lots) == 5 and len(items[0].in_ad) == 2
    clusters, items4, _ = real("case4_73276-1")
    assert clusters == () and items4 == []


@pytest.mark.parametrize("case", ["case1_40068-1", "case2_12250-1", "case7_53561-1"])
def test_district_clusters_come_first_when_the_cap_applies(case):
    _, items, _ = real(case)
    flags = [bool(i.in_ad) for i in items]
    assert flags == sorted(flags, reverse=True)  # every item touching the district precedes every one that does not


@pytest.mark.parametrize("case", ["case1_40068-1", "case2_12250-1", "case5_9201-1", "case6_55513-1", "case7_53561-1", "case8_51746-1"])
def test_banks_and_city_agencies_are_never_listed_as_borrowers(case):
    clusters, _, _ = real(case)
    from watchline.pr.owner_types import classify
    assert all(classify(b) not in {"lender", "public"} for c in clusters for b in c.borrowers)
