"""The HPD litigation collector (specs/research-phase.md): recent respondents shared by core buildings are level 2 links that never
count as a second, supporting link."""

from collections import Counter

from tests.fakes import fake_cypher, fake_sql, fake_watchline_sql, load_fixture
from tests.test_levels import CORES, FOOTPRINTS
from watchline.pr.analysis import Runners, analyze
from watchline.pr.collectors.hpd_litigation import merge_names, split_respondents
from watchline.pr.levels import PairLink, relied_on

CASE = "case9_10594-1"
A, B, C = CORES[CASE]
TODAY = "2026-12-28"


def case(rows, fail=False, core=None):
    fx = load_fixture(CASE)
    fx["footprints"], fx["litigation"] = FOOTPRINTS, rows
    sql = fake_sql(fx)

    def run(query, params):
        if fail and query.id == "Q-hpd-litigation":
            raise RuntimeError("no table")
        return sql(query, params)

    return analyze(fx["portfolio_id"], fx["ad"], Runners(fake_cypher(fx), run, fake_watchline_sql(fx)), cluster=core or CORES[CASE], today=TODAY)


def row(bbl, respondent, n=1, opened="2025-03-01"):
    return {"litigationid": n, "bbl": bbl, "casetype": "Tenant Action", "caseopendate": opened, "casestatus": "CLOSED",
            "findingofharassment": None, "respondent": respondent}


def items(a):
    return [i for i in a.ledger.items if i.kind == "litigation"]


def test_splitting_keeps_company_suffixes_and_drops_et_al():
    assert split_respondents("HARRISON HILLS 55, LLC,ROBERT KHOMARI") == ("HARRISON HILLS 55 LLC", "ROBERT KHOMARI")
    assert split_respondents("2322 GRAND LLC,RAFAEL PEREZ   ET AL") == ("2322 GRAND LLC", "RAFAEL PEREZ")
    assert split_respondents(None) == () and split_respondents("  ") == ()


def test_spelling_variants_are_one_party_but_different_building_companies_are_not():
    m = merge_names(Counter({"ISSAKA MAIGUZO": 5, "ISSAKA MAIGUIZO": 1, "FORDHAM FULTON REALTY": 2, "FORDHAM FULTON REALTY CORP": 3,
                             "1970 UNIVERSITY LLC": 4, "1970 UNIVERSITY AVE LLC": 1, "ROBERT KHOMARI": 2}))
    assert m["ISSAKA MAIGUIZO"] == "ISSAKA MAIGUZO"
    assert m["FORDHAM FULTON REALTY"] == m["FORDHAM FULTON REALTY CORP"] == "FORDHAM FULTON REALTY CORP"
    assert m["1970 UNIVERSITY LLC"] != m["1970 UNIVERSITY AVE LLC"] and m["ROBERT KHOMARI"] == "ROBERT KHOMARI"


def test_a_recent_respondent_on_two_core_buildings_is_a_level_2_link_with_a_dated_ledger_item():
    a = case([row(A, "CAP 1 LLC,MICHAEL RUBIN", 1, "2022-05-01"), row(B, "MICHAEL RUBIN", 2, "2025-02-02"), row(C, "OTHER LLC", 3)])
    its = items(a)
    assert len(its) == 1 and its[0].entities == ("MICHAEL RUBIN",) and its[0].role == "operation"
    assert its[0].level == 2 and its[0].capacity == "operator" and its[0].as_of == "2025-02-02"
    assert "2 housing cases for 2 buildings" in its[0].claim and "from 2022 to 2025" in its[0].claim
    link = next(l for l in a.levels.links if l.key == "respondent:MICHAEL RUBIN")
    assert link.level == 2 and not link.corroborates


def test_old_cases_are_history_and_make_no_link():
    a = case([row(A, "MICHAEL RUBIN", 1, "2017-05-01"), row(B, "MICHAEL RUBIN", 2, "2020-02-02")])
    its = items(a)
    assert len(its) == 1 and its[0].role == "context" and its[0].tier == "none" and its[0].level is None
    assert "history and did not count toward the level" in its[0].claim and "from 2017 to 2020" in its[0].claim
    assert not [l for l in a.levels.links if l.key.startswith("respondent:")]


def test_one_building_only_is_not_a_link_and_records_a_none_found_check():
    a = case([row(A, "MICHAEL RUBIN"), row(B, "SOMEONE ELSE")])
    assert not items(a)
    assert any(i.kind == "check" and i.outcome == "none_found" and "litigation" in i.claim for i in a.ledger.items)


def test_no_rows_is_not_in_data_and_a_failed_query_is_failed():
    assert any(i.kind == "check" and i.outcome == "not_in_data" and "litigation" in i.claim for i in case([]).ledger.items)
    assert any(i.kind == "check" and i.outcome == "failed" and "litigation" in i.claim for i in case([], fail=True).ledger.items)


def test_a_respondent_link_is_never_a_second_link():
    firm = PairLink((A, B), 2, "person:X", "x", (), True)
    soft = PairLink((A, B), 2, "respondent:Y", "y", (), False)
    assert relied_on((A, B), [firm, soft]) == [firm]                     # another link holds the level: the respondent stays out
    assert relied_on((A, B), [soft]) == [soft]                           # nothing else: it is the level's only (fragile) support
    assert relied_on((A, B), [PairLink((A, B), 1, "deedowner:Z", "z", (), True), soft]) == [PairLink((A, B), 1, "deedowner:Z", "z", (), True)]


def test_a_respondent_does_not_change_the_level_the_fragile_flag_or_the_reasons():
    base = case([])
    a = case([row(A, "MICHAEL RUBIN"), row(B, "MICHAEL RUBIN"), row(C, "MICHAEL RUBIN")])
    assert a.levels.level == base.levels.level == 2
    assert a.levels.fragile == base.levels.fragile and a.levels.reasons == base.levels.reasons
    assert "MICHAEL RUBIN" not in a.levels.detail and items(a)[0].tier == "medium"


def test_cases_in_one_year_read_as_in_that_year():
    a = case([row(A, "MICHAEL RUBIN", 1, "2025-04-01"), row(B, "MICHAEL RUBIN", 2, "2025-09-01")])
    assert ", in 2025" in items(a)[0].claim


def seven_a(bbl, n=9, opened="2024-06-01"):
    return {**row(bbl, "SOME LLC", n, opened), "casetype": "7A"}


def test_a_7a_case_is_shown_as_a_receiver_signal_and_sets_no_level():
    base = case([])
    a = case([seven_a(A), seven_a(B, 10)])
    it = next(i for i in items(a) if "7A" in i.claim)
    assert it.capacity == "receiver" and it.level is None and it.role == "context" and "did not count toward the level" in it.claim
    assert "2 7A cases" in it.claim and "2 buildings" in it.claim
    assert a.levels.level == base.levels.level and a.levels.reasons == base.levels.reasons


def test_no_7a_case_is_a_none_found_check_and_the_court_line_names_what_was_not_read():
    a = case([row(A, "X LLC")])
    assert any(i.kind == "check" and i.outcome == "none_found" and "7A" in i.claim for i in a.ledger.items)
    assert any(i.outcome == "not_checked" and "HPD housing litigation was checked" in i.claim and "receivership orders" in i.claim for i in a.ledger.items)
