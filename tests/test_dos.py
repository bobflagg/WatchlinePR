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
    assert any(i.outcome == "not_checked" and "receivership orders" in i.claim and "Department of State" not in i.claim for i in checks)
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
    assert not [i for i in hub.ledger.items if i.kind == "dos" and "at the same address" in i.claim]   # no alias support
    assert [i for i in hub.ledger.items if i.kind == "dos" and "many other entities also use" in i.claim]   # only a weak lead
    small = run("case9_10594-1", rows(2, 3))
    assert [i for i in small.ledger.items if i.kind == "dos" and "at the same address" in i.claim] and pairs is not None


def _rows(names, agent, day="2022-06-27", entities=(48, 40)):
    return [{"nameKey": n, "dosId": n, "entityType": "DOMESTIC LIMITED LIABILITY COMPANY", "jurisdiction": "NEW YORK", "filingDate": day,
             "processName": agent[i % len(agent)], "processAddress": f"ADDR {i}", "processAddressEntities": entities[i % len(entities)]}
            for i, n in enumerate(names)]


def test_same_day_filings_and_a_shared_attorney_at_hub_addresses_are_worded_as_weak_leads():
    names = ["CAP 2291 UNIVERSE ST PROPERTY OWNER LLC", "CAP 2322 GRAND AVE PROPERTY OWNER LLC", "CAP 41 W 184 PROPERTY OWNER LLC"]
    agents = ["michael bollag, esq. - goldfarb & fleece llp", "michael BOLLAG, ESQ.", "michael bollag, esq. - goldfarb & fleece llp"]
    a = run("case9_10594-1", _rows(names, agents))
    dos = [i.claim for i in a.ledger.items if i.kind == "dos"]
    assert any("were all filed on 2022-06-27" in c and "not a link" in c for c in dos)
    agent = next(c for c in dos if "same process agent" in c)
    assert "an attorney" in agent and "BOLLAG" not in agent.upper() and "law firm or filing service" in agent
    assert a.levels.level == 2 and all(i.level is None and i.tier == "none" for i in a.ledger.items if i.kind == "dos")


def test_a_single_filing_day_or_agent_makes_no_lead():
    a = run("case9_10594-1", _rows(["CAP 41 W 184 PROPERTY OWNER LLC"], ["x"]))
    assert not [i for i in a.ledger.items if i.kind == "dos" and ("all filed" in i.claim or "same process agent" in i.claim)]


def test_the_report_lists_the_same_day_filing_before_the_shared_attorney(tmp_path):
    from watchline.pr.report_facts import couldnt_confirm
    names = ["CAP 2291 UNIVERSE ST PROPERTY OWNER LLC", "CAP 2322 GRAND AVE PROPERTY OWNER LLC", "CAP 41 W 184 PROPERTY OWNER LLC"]
    a = run("case9_10594-1", _rows(names, ["michael bollag, esq.", "michael bollag, esq. - goldfarb & fleece llp"]))
    texts = [s["text"] for s in couldnt_confirm(a, a.ledger)]
    day = next(i for i, t in enumerate(texts) if "were all filed on" in t)
    agent = next(i for i, t in enumerate(texts) if "same process agent" in t)
    assert day < agent
