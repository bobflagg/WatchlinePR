"""Collector tests on small hand-built fixtures that mirror the real patterns (Cases 3 and 5)."""

from tests.fakes import fake_cypher, fake_sql
from watchline.pr.collectors.deeds import collect_deeds
from watchline.pr.collectors.hpd_roles import collect_hpd_roles
from watchline.pr.collectors.load_portfolio import load_portfolio
from watchline.pr.collectors.scope_ad import scope_ad
from watchline.pr.ledger import Ledger


def lot(bbl, addr, units=10):
    return {"bbl": bbl, "address": addr, "unitsRes": units, "buildingClass": "C1", "yearBuilt": 1920}


def deed(bbl, doc, date, grantees, grantors=(), amount=0):
    return {"bbl": bbl, "documentId": doc, "docType": "DEED", "recordedDate": date, "amount": amount,
            "grantees": list(grantees), "grantors": list(grantors)}


def hpd(bbl, reg, kind, name=None, first=None, last=None, house=None, street=None, city=None, date="2025-09-01"):
    return {"bbl": bbl, "registrationid": reg, "lastregistrationdate": date, "type": kind, "contactdescription": None,
            "corporationname": name, "firstname": first, "lastname": last, "businesshousenumber": house,
            "businessstreetname": street, "businessapartment": None, "businesscity": city, "businessstate": "NY",
            "businesszip": None}


def fixture():
    # one owner company on three lots (like Case 3), one lot in another district, one HDFC lot, one no-deed lot
    bbls = ["1", "2", "3", "4", "5"]
    return {
        "portfolio_id": "T-1", "ad": 86,
        "lots": [lot(b, f"{b} TEST ST") for b in bbls],
        "landlords": [{"nodeId": 1, "name": "PAT OWNER", "businessAddress": "1 MAIN ST", "isMasked": False, "bbls": bbls}],
        "edges": [],
        "pluto": [{"bbl": "1", "assem_dist": "86"}, {"bbl": "2", "assem_dist": "86"}, {"bbl": "3", "assem_dist": "77"},
                  {"bbl": "4", "assem_dist": "86"}, {"bbl": "5", "assem_dist": "86"}],
        "deeds": [
            deed("1", "D1", "2010-01-01", ["OLD HOLDER LLC"]), deed("1", "D2", "2022-07-12", ["34 TEST LLC"]),
            deed("2", "D3", "2022-07-14", ["34 TEST LLC"]), deed("3", "D4", "2022-07-22", ["34 TEST LLC"]),
            deed("4", "D5", "2015-05-01", ["MAIN ST HOUSING DEVELOPMENT FUND CORPORATION"]),
        ],
        "hpd": [
            hpd("1", 11, "CorporateOwner", name="34 TEST LLC"), hpd("2", 12, "CorporateOwner", name="34 TEST LLC"),
            hpd("3", 13, "CorporateOwner", name="34 TEST LLC"), hpd("4", 14, "CorporateOwner", name="MAIN ST HDFC"),
            hpd("1", 11, "HeadOfficer", first="Pat", last="Owner"), hpd("2", 12, "HeadOfficer", first="PAT", last="OWNER"),
            hpd("3", 13, "HeadOfficer", first="Pat", last="Owner"),
            hpd("4", 14, "HeadOfficer", first="Sam", last="Else"),
            hpd("1", 11, "Agent", first="Marc", last="Katz", house="3900", street="12TH AVENUE", city="Brooklyn"),
            hpd("2", 12, "Agent", first="Marc", last="Katz", house="3900", street="12TH AVENUE", city="Brooklyn"),
            hpd("1", 11, "SiteManager", first="Marc", last="Katz", date="2025-08-01"),
        ],
    }


def run_all(fx):
    portfolio = load_portfolio(fake_cypher(fx), fx["portfolio_id"])
    ledger = Ledger()
    scope = scope_ad(fake_sql(fx), portfolio, fx["ad"], ledger)
    deeds = collect_deeds(fake_cypher(fx), portfolio, scope, ledger)
    hpd_findings = collect_hpd_roles(fake_sql(fx), portfolio, scope, ledger)
    return portfolio, scope, deeds, hpd_findings, ledger


def test_latest_deed_picks_most_recent_and_types():
    _, _, deeds, _, _ = run_all(fixture())
    assert deeds.latest["1"].owners == ("34 TEST LLC",) and deeds.latest["1"].recorded == "2022-07-12"
    assert deeds.latest["4"].owner_type == "hdfc"
    assert deeds.latest["5"].owner_type == "no_deed"


def test_deed_items_group_lots_by_owner_and_type():
    _, _, _, _, ledger = run_all(fixture())
    deed_items = {i.entities[0]: i for i in ledger.items if i.kind == "deed"}
    llc = deed_items["34 TEST LLC"]
    assert llc.lots == ("1", "2", "3") and llc.in_ad == ("1", "2") and llc.tier == "strong"
    assert llc.source_date == "2022-07-22"
    assert deed_items["MAIN ST HOUSING DEVELOPMENT FUND CORPORATION"].tier == "none"  # a single lot is not a link
    types = {i.claim: i for i in ledger.items if i.kind == "owner_type"}
    hdfc = [i for i in ledger.items if i.kind == "owner_type" and "type hdfc" in i.claim][0]
    assert hdfc.tier == "negative" and hdfc.lots == ("4",)
    assert any(i.kind == "check" and i.outcome == "none_found" and "No deed" in i.claim for i in ledger.items)
    assert types  # at least the llc and hdfc types


def test_hdfc_plus_llc_is_flagged():
    fx = fixture()
    fx["deeds"].append(deed("5", "D9", "2020-01-01", ["X HDFC", "Y LLC"]))
    _, _, deeds, _, ledger = run_all(fx)
    assert deeds.latest["5"].owner_type == "hdfc_plus_llc"
    item = [i for i in ledger.items if "hdfc_plus_llc" in i.claim][0]
    assert "needs a person's look" in item.claim and item.tier == "none"


def test_person_across_owner_companies_is_strong():
    _, _, _, hpd_findings, ledger = run_all(fixture())
    item = [i for i in ledger.items if i.kind == "hpd_role" and i.entities[0] == "PAT OWNER"][0]
    assert item.role == "ownership" and item.tier == "strong"
    assert item.lots == ("1", "2", "3") and item.in_ad == ("1", "2")
    assert hpd_findings.owner_side["PAT OWNER"] == frozenset({"1", "2", "3"})  # case-insensitive merge of exact names


def test_manager_and_agent_office_are_operation_evidence():
    _, _, _, hpd_findings, ledger = run_all(fixture())
    manager = [i for i in ledger.items if i.kind == "hpd_role" and i.entities[0] == "MARC KATZ"][0]
    assert manager.role == "operation" and manager.tier == "medium" and manager.lots == ("1", "2")
    office = [i for i in ledger.items if i.kind == "agent_office"][0]
    assert "3900 12TH AVENUE BROOKLYN" in office.claim and office.lots == ("1", "2")
    assert hpd_findings.agent_offices["3900 12TH AVENUE BROOKLYN"] == frozenset({"1", "2"})


def test_unregistered_lots_are_recorded_not_guessed():
    _, _, _, hpd_findings, ledger = run_all(fixture())
    assert hpd_findings.unregistered == ("5",)
    assert any(i.kind == "check" and i.outcome == "none_found" and "HPD registration" in i.claim and i.lots == ("5",) for i in ledger.items)


def test_every_item_has_a_source_and_query():
    _, _, _, _, ledger = run_all(fixture())
    assert ledger.items and all(i.source and i.query_id for i in ledger.items)


def _with_end_dates(ends):
    fx = fixture()
    for row in fx["hpd"]:
        if row["registrationid"] in ends:
            row["registrationenddate"] = ends[row["registrationid"]]
    return fx


def _run_with_today(fx, today):
    portfolio = load_portfolio(fake_cypher(fx), fx["portfolio_id"])
    ledger = Ledger()
    scope = scope_ad(fake_sql(fx), portfolio, fx["ad"], ledger)
    collect_hpd_roles(fake_sql(fx), portfolio, scope, ledger, today=today)
    return ledger


def test_hpd_status_is_current_when_every_lot_has_an_unexpired_registration():
    fx = _with_end_dates({11: "2026-09-01", 12: "2026-09-01", 13: "2026-09-01", 14: "2026-09-01"})
    ledger = _run_with_today(fx, "2026-06-01")
    person = [i for i in ledger.items if i.kind == "hpd_role" and i.entities[0] == "PAT OWNER"][0]
    assert person.status == "current" and person.as_of == "2025-09-01"
    office = [i for i in ledger.items if i.kind == "agent_office"][0]
    assert office.status == "current"


def test_hpd_status_is_historical_when_one_registration_has_expired():
    fx = _with_end_dates({11: "2026-09-01", 12: "2026-09-01", 13: "2025-09-01"})
    ledger = _run_with_today(fx, "2026-06-01")
    person = [i for i in ledger.items if i.kind == "hpd_role" and i.entities[0] == "PAT OWNER"][0]
    assert person.status == "historical"
    agent_office = [i for i in ledger.items if i.kind == "agent_office"][0]
    assert agent_office.status == "current"   # the agent's two lots (1 and 2) are unexpired


def test_hpd_status_is_unknown_without_end_dates():
    ledger = _run_with_today(fixture(), "2026-06-01")
    assert all(i.status is None for i in ledger.items if i.kind in ("hpd_role", "agent_office"))
