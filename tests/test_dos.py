"""The DOS collector (specs/dos-collector.md): name-match leads that never change a level."""

from tests.fakes import fake_cypher, fake_sql, fake_watchline_sql, load_fixture
from tests.test_levels import CORES, FOOTPRINTS
from watchline.pr.analysis import Runners, analyze
from watchline.pr.collectors.dos import dos_keys


def run(case, dos, core=None):
    fx = load_fixture(case)
    fx["footprints"], fx["dos"] = FOOTPRINTS, dos
    return analyze(fx["portfolio_id"], fx["ad"], Runners(fake_cypher(fx), fake_sql(fx), fake_watchline_sql(fx)), cluster=core or CORES[case])


def test_keys_cover_street_words_and_hdfc_endings():
    assert "1699 TOPPING AVENUE LLC" in dos_keys("1699 TOPPING AVE LLC")
    assert "BURNSIDE HOUSING DEVELOPMENT FUND CORPORATION" in dos_keys("BURNSIDE HDFC")
    assert dos_keys("ACME LLC") == ["ACME LLC"]


def test_no_records_is_one_none_found_check_and_a_court_check_stays_not_checked():
    a = run("case9_10594-1", [])
    checks = [i for i in a.ledger.items if i.kind == "check"]
    assert any(i.outcome == "none_found" and "DOS filing" in i.claim for i in checks)
    assert any(i.outcome == "not_checked" and "Court records" in i.claim and "Department of State" not in i.claim for i in checks)
    assert a.levels.level == 2


def test_one_and_several_records_are_worded_as_name_matches_and_change_no_level():
    base = run("case9_10594-1", [])
    names = [n for i in base.ledger.items if i.kind == "check" and i.outcome == "none_found" and "DOS" in i.claim for n in i.entities]
    name = "ESTATE REALTY GROUP INC"
    rows = [{"nameKey": name, "dosId": "1", "entityType": "DOMESTIC BUSINESS CORPORATION", "jurisdiction": "NEW YORK",
             "filingDate": "2001-05-04", "processName": "AGENT CO", "processAddress": "1 MAIN ST", "processAddressEntities": 3},
            {"nameKey": name, "dosId": "2", "entityType": "FOREIGN BUSINESS CORPORATION", "jurisdiction": "DELAWARE",
             "filingDate": "2010-01-02", "processName": "AGENT CO", "processAddress": "1 MAIN ST", "processAddressEntities": 3}]
    a = run("case9_10594-1", rows)
    dos = [i for i in a.ledger.items if i.kind == "dos"]
    assert names is not None and any("2 DOS filings share the name ESTATE REALTY GROUP INC" in i.claim and "did not pick one" in i.claim for i in dos)
    assert all(i.level is None and i.tier == "none" and i.role == "context" for i in dos)
    assert a.levels.level == base.levels.level


def test_a_lookup_that_fails_is_a_failed_check_not_an_error():
    fx = load_fixture("case9_10594-1")
    fx["footprints"] = FOOTPRINTS
    cy = fake_cypher(fx)

    def broken(query, params):
        if query.id == "Q-dos-by-name":
            raise RuntimeError("no DosEntity")
        return cy(query, params)

    a = analyze(fx["portfolio_id"], fx["ad"], Runners(broken, fake_sql(fx), fake_watchline_sql(fx)), cluster=CORES["case9_10594-1"])
    assert any(i.kind == "check" and i.outcome == "failed" and "DOS lookup failed" in i.claim for i in a.ledger.items)
    assert a.levels.level == 2


def test_a_process_agent_shared_at_a_hub_address_is_ignored():
    base = run("case9_10594-1", [])
    pairs = [i.entities for i in base.ledger.items if i.kind == "check" and "DOS" in i.claim]
    rows = lambda n, e: [{"nameKey": x, "dosId": x, "entityType": "DOMESTIC LIMITED LIABILITY COMPANY", "jurisdiction": "NEW YORK",
                          "filingDate": "2015-01-01", "processName": "CT CORP", "processAddress": "HUB", "processAddressEntities": e}
                         for x in ("ESTATE REALTY GROUP INC", "CAP 41 W 184 PROPERTY OWNER LLC")]
    hub = run("case9_10594-1", rows(2, 64000))
    assert not [i for i in hub.ledger.items if i.kind == "dos" and "same process agent" in i.claim]
    small = run("case9_10594-1", rows(2, 3))
    assert [i for i in small.ledger.items if i.kind == "dos" and "same process agent" in i.claim] and pairs is not None
