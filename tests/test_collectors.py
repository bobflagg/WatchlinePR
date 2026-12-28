import pytest

from tests.fakes import fake_cypher, fake_sql, load_fixture
from watchline.pr.collectors.load_portfolio import PortfolioNotFound, load_portfolio
from watchline.pr.collectors.scope_ad import scope_ad
from watchline.pr.ledger import Ledger

CASES = [
    "case1_40068-1", "case2_12250-1", "case3_67848-1", "case4_73276-1",
    "case5_9201-1", "case6_55513-1", "case7_53561-1", "case8_51746-1",
]


@pytest.mark.parametrize("name", CASES)
def test_load_portfolio_matches_fixture(name):
    fx = load_fixture(name)
    portfolio = load_portfolio(fake_cypher(fx), fx["portfolio_id"])
    assert len(portfolio.lots) == fx["expect"]["lots"]
    assert len(portfolio.landlords) == fx["expect"]["landlords"]
    assert len(portfolio.edges) == fx["expect"]["edges"]
    assert portfolio.warnings == ()


@pytest.mark.parametrize("name", CASES)
def test_scope_ad_counts_district_lots(name):
    fx = load_fixture(name)
    portfolio = load_portfolio(fake_cypher(fx), fx["portfolio_id"])
    ledger = Ledger()
    scope = scope_ad(fake_sql(fx), portfolio, fx["ad"], ledger)
    assert sorted(scope.in_ad) == sorted(fx["expect"]["in_ad"])
    assert scope.unknown == ()
    item = ledger.items[0]
    assert item.kind == "ad_scope" and sorted(item.in_ad) == sorted(fx["expect"]["in_ad"])
    assert set(item.in_ad) <= set(item.lots)


def test_case5_has_three_district_lots_not_two():
    # Planning undercounted this at 2 by pre-filtering PLUTO on unit count; PLUTO's AD covers all three.
    fx = load_fixture("case5_9201-1")
    portfolio = load_portfolio(fake_cypher(fx), fx["portfolio_id"])
    assert len(scope_ad(fake_sql(fx), portfolio, 86, Ledger()).in_ad) == 3


def test_unknown_district_is_recorded_not_guessed():
    fx = load_fixture("case3_67848-1")
    fx["pluto"] = [r for r in fx["pluto"] if r["bbl"] != "2028050051"]
    portfolio = load_portfolio(fake_cypher(fx), fx["portfolio_id"])
    ledger = Ledger()
    scope = scope_ad(fake_sql(fx), portfolio, "86", ledger)
    assert scope.unknown == ("2028050051",)
    assert scope.in_ad == ("2027990014",)
    assert [i.kind for i in ledger.items] == ["ad_scope", "check"]
    assert ledger.items[1].outcome == "not_in_data" and "no Assembly District" in ledger.items[1].claim


def test_uncovered_lot_is_a_warning():
    fx = load_fixture("case3_67848-1")
    fx["landlords"][0]["bbls"] = fx["landlords"][0]["bbls"][:-1]
    portfolio = load_portfolio(fake_cypher(fx), fx["portfolio_id"])
    assert any("2033550037" in w for w in portfolio.warnings)


def test_missing_portfolio_raises():
    fx = load_fixture("case3_67848-1")
    fx["lots"], fx["landlords"] = [], []
    with pytest.raises(PortfolioNotFound):
        load_portfolio(fake_cypher(fx), fx["portfolio_id"])


def test_district_counts_checked_by_hand():
    # Counts checked against Neo4j and PLUTO on 2026-12-21 (Case 2 against the 8 lots Bob and Claude verified).
    expected = {"case1_40068-1": 57, "case2_12250-1": 8, "case7_53561-1": 10, "case8_51746-1": 4}
    for name, n in expected.items():
        fx = load_fixture(name)
        portfolio = load_portfolio(fake_cypher(fx), fx["portfolio_id"])
        assert len(scope_ad(fake_sql(fx), portfolio, 86, Ledger()).in_ad) == n, name
