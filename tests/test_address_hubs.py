"""Address-hub collector on the real fixtures (hand-checked against the 2026-12-22 capture)."""

import pytest

from tests.fakes import fake_cypher, load_fixture
from tests.test_deeds_hpd import run_all
from watchline.pr.collectors.address_hubs import collect_address_hubs, distinct_surnames
from watchline.pr.names import street_prefix


@pytest.mark.parametrize("address,expected", [
    ("66 MINEOLA AVENUE UNIT1, R H NY", "66 MINEOLA AVENUE"),
    ("66 MINEOLA AVENUE 333, R H NY", "66 MINEOLA AVENUE"),
    ("36 WEST 37 STREET 8 FL, MANHATTAN NY", "36 WEST 37 STREET"),
    ("2751 GRAND CONCOURSE NA, BRONX NY", "2751 GRAND CONCOURSE"),
    ("2751 GRAND CONCOURSE, BRONX NY", "2751 GRAND CONCOURSE"),
    ("2707 SEDGWICK AVENUE 2E, BRONX NY", "2707 SEDGWICK AVENUE"),
    ("262 WEST 38 STREET 307, MANHATTAN NY", "262 WEST 38 STREET"),
    ("1 WEST FARMS SQUARE PLAZA, BRONX NY", "1 WEST FARMS SQUARE PLAZA"),
    ("3900 12 AVENUE, BROOKLYN NY", "3900 12 AVENUE"),
    ("", ""),
    (None, ""),
])
def test_street_prefix(address, expected):
    assert street_prefix(address) == expected


def test_close_surname_spellings_count_once():
    assert distinct_surnames({"MAGUIZO", "MAIGUZO", "MUSTAFAJ", "KHOMARI", "KONG"}) == 4
    assert distinct_surnames({"YAM", "RODRIGUEZ", "KHAKSHOURI", "MAIGUZO", "MUSTAFAJ", "RODFAR", "HASSAN", "NAJARO"}) == 8


def hubs_for(case):
    fx = load_fixture(case)
    portfolio, scope, _, _, ledger = run_all(fx)
    found = collect_address_hubs(fake_cypher(fx), portfolio, scope, ledger)
    return found, scope, ledger


def test_masked_office_is_reported_with_its_portfolio_count_case1():
    found, scope, ledger = hubs_for("case1_40068-1")
    assert set(found.hubs) == {"2751 GRAND CONCOURSE"}  # West Farms Square Plaza is not shared
    hub = found.hubs["2751 GRAND CONCOURSE"]
    assert hub.kind == "masked" and hub.portfolios == 9 and len(hub.lots) == 109
    item = [i for i in ledger.items if i.kind == "address_hub"][0]
    assert item.tier == "negative" and item.role == "context" and "not evidence of one owner" in item.claim
    assert set(item.in_ad) == set(item.lots) & set(scope.in_ad)


def test_unmasked_postal_hub_is_found_case2_and_variants_do_not_inflate():
    found, _, _ = hubs_for("case2_12250-1")
    assert found.hubs["66 MINEOLA AVENUE"].kind == "multi_name"
    assert found.hubs["8 WEST 36 STREET"].kind == "masked"
    assert "36 WEST 37 STREET" not in found.hubs  # Maguizo/Maiguzo is one person, so 4 surnames, below the cut-off


@pytest.mark.parametrize("case,address,portfolios", [
    ("case3_67848-1", "3900 12 AVENUE", 30),
    ("case5_9201-1", "1245 51 STREET", 36),
    ("case7_53561-1", "2751 GRAND CONCOURSE", 9),
    ("case8_51746-1", "2751 GRAND CONCOURSE", 9),
])
def test_masked_addresses_in_other_cases(case, address, portfolios):
    found, _, _ = hubs_for(case)
    assert set(found.hubs) == {address} and found.hubs[address].portfolios == portfolios


@pytest.mark.parametrize("case", ["case4_73276-1", "case6_55513-1"])
def test_ordinary_owner_addresses_are_not_hubs(case):
    found, _, ledger = hubs_for(case)
    assert found.hubs == {} and not [i for i in ledger.items if i.kind == "address_hub"]
    assert found.addresses  # the address is still reported, just not as a hub
