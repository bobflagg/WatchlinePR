"""resolve_entities: spelling merges need a shared HPD record; everything weaker is only proposed."""

from dataclasses import replace

import pytest

from tests.fakes import fake_cypher, load_fixture
from tests.test_deeds_hpd import fixture, run_all
from watchline.pr.collectors.address_hubs import AddressFindings, Hub, collect_address_hubs
from watchline.pr.collectors.resolve_entities import (
    abbreviation_key, resolve_entities, similar_companies, similar_people,
)
from watchline.pr.names import address_key


@pytest.mark.parametrize("a,b,expected", [
    ("NICOLAS BENHAMMOU", "NICOLAS BENHAMMOV", True),
    ("ISSAKA MAGUIZO", "ISSAKA MAIGUZO", True),
    ("ISHAY KHAKSHOURI", "MICHAEL KHAKSHOURI", False),   # different first names: not spelling
    ("KENNY NASAB", "KOUROSH NASAB", False),             # an alias, never a spelling variant
    ("INSU KONG", "MYONGSU KONG", False),
    ("JOHN SMITH", "JOHN SMITH", False),
])
def test_similar_people(a, b, expected):
    assert similar_people(a, b) is expected


@pytest.mark.parametrize("a,b,expected", [
    ("2180 W LLC", "2180 WALTON LLC", True),
    ("3001 A LLC", "3001 LLC", True),
    ("1699 TOPPING AVE LLC", "1699 TOPPING AVENUE LLC", True),
    ("SERVIAM GARDENS ASSOCIATES L P", "SERVIAM GARDENS ASSOCIATES LP", True),
    ("92ND STREET 4 LLC", "92ND STREET 6 LLC", False),          # numbered sibling companies are different companies
    ("JAGUAR HOLDINGS 4 LLC", "JAGUAR HOLDINGS 6 LLC", False),
    ("2180 W LLC", "2183 M LLC", False),
    ("RECLAIM HDFC", "RECLAIM ROUND II HDFC", False),
    ("LANDMARK ASSOCIATES-1 LLC", "LANDMARK ASSOCIATES-2 LLC", False),      # numbers must match exactly
    ("1242 SUPERIOR APARTMENT I LLC", "1242 SUPERIOR APARTMENT II LLC", False),   # so must roman numerals
    ("GWONG REALTY INC", "GWONG REALTY LLC", False),                        # different legal forms
    ("MAJOR ASSOCIATES", "MAJOR ASSOCIATES LLC", False),
    ("C E S REALTY CORP", "S F REALTY CORP", False),                        # initials are not a missing letter
    ("J & K REALTY CO", "S & Y REALTY CO", False),
    ("1970 UNIVERSITY REALTY CORP", "1970 UNIVERSTIY REALTY CORP", True),   # a typo
    ("2414 CRESTON REALTY CORPORATION", "2414 CRESTON REALTY CORP", True),
])
def test_similar_companies(a, b, expected):
    assert similar_companies(a, b) is expected


def test_abbreviation_key_and_address_key():
    assert abbreviation_key("1699 TOPPING AVE LLC") == abbreviation_key("1699 TOPPING AVENUE LLC")
    assert address_key("262 WEST 38TH STREET NEW YORK") == address_key("262 WEST 38TH NEW YORK") == "262 WEST 38"
    assert address_key("66 MINEOLA AVENUE ROSLYN HEIGHTS") == address_key("66 MINEOLA AVENUE") == "66 MINEOLA"
    assert address_key("36 WEST 37TH STREET NEW YORK") == address_key("36 WEST 37 STREET") != address_key("8 WEST 36TH STREET")


def resolve(case):
    fx = load_fixture(case)
    portfolio, scope, deeds, hpd, ledger = run_all(fx)
    hubs = collect_address_hubs(fake_cypher(fx), portfolio, scope, ledger)
    return resolve_entities(portfolio, scope, deeds, hpd, hubs, ledger), ledger


def test_case4_benhammou_spelling_merges_automatically():
    result, ledger = resolve("case4_73276-1")
    person = [m for m in result.merges if m.kind == "person"]
    assert len(person) == 1 and person[0].names == ("NICOLAS BENHAMMOU", "NICOLAS BENHAMMOV")
    assert result.canonical["NICOLAS BENHAMMOV"] == "NICOLAS BENHAMMOU"
    item = [i for i in ledger.items if i.kind == "merge" and "BENHAMMOU" in i.claim][0]
    assert item.tier == "none" and item.role == "context" and "HPD registrations" in item.source
    assert "WEST 38" not in item.claim  # no street addresses in claims


def test_case2_maguizo_merges_but_numbered_sibling_companies_do_not():
    result, _ = resolve("case2_12250-1")
    assert [m.names for m in result.merges] == [("ISSAKA MAGUIZO", "ISSAKA MAIGUZO")]
    assert result.canonical["ISSAKA MAGUIZO"] == "ISSAKA MAIGUZO"
    assert result.canonical["92ND STREET 4 LLC"] == "92ND STREET 4 LLC" and result.proposals == ()


def test_case5_same_lot_same_day_deed_names_merge():
    result, ledger = resolve("case5_9201-1")
    assert sorted(m.names for m in result.merges) == [("2180 W LLC", "2180 WALTON LLC"), ("3001 A LLC", "3001 LLC")]
    assert result.proposals == ()
    # the HPD-registered name is the one kept
    assert result.canonical["2180 WALTON LLC"] == "2180 W LLC" and result.canonical["3001 A LLC"] == "3001 LLC"
    item = [i for i in ledger.items if i.kind == "merge" and "2180" in i.claim][0]
    assert "2023-08-16" in item.claim and "counted as one owner" in item.claim and item.source.startswith("ACRIS")
    assert item.in_ad  # the 2180 lot is in AD 86


def test_a_pair_without_a_shared_record_is_only_proposed():
    # same lot but different days, and no HPD address for either name: proposed, never merged
    portfolio, scope, deeds, hpd, ledger = run_all(fixture())
    deeds = replace(deeds, same_day={("1", "2022-07-12"): frozenset({"34 TEST LLC"}), ("1", "2015-01-01"): frozenset({"34 TESTS LLC"})})
    hubs = AddressFindings({}, {})
    result = resolve_entities(portfolio, scope, deeds, hpd, hubs, ledger)
    assert result.merges == () and [p.names for p in result.proposals] == [("34 TEST LLC", "34 TESTS LLC")]
    assert ledger.items[-1].claim.startswith("Possibly the same company, not merged")


@pytest.mark.parametrize("case", ["case3_67848-1", "case6_55513-1", "case7_53561-1", "case8_51746-1"])
def test_cases_without_variants_have_nothing_to_resolve(case):
    result, ledger = resolve(case)
    assert result.merges == () and result.proposals == ()
    assert not [i for i in ledger.items if i.kind == "merge"]


def hand_built(addresses, hub_prefixes=()):
    portfolio, scope, deeds, hpd, ledger = run_all(fixture())
    hpd = replace(
        hpd, owner_side={"JOHN SMITH": frozenset({"1"}), "JOHN SMYTH": frozenset({"2"})},
        addresses={n: frozenset(a) for n, a in addresses.items()}, registrations={"JOHN SMITH": ("11",), "JOHN SMYTH": ("12",)},
    )
    hubs = AddressFindings({p: Hub(p, "masked", ("1",), (), 9) for p in hub_prefixes}, {})
    return resolve_entities(portfolio, scope, deeds, hpd, hubs, ledger)


def test_shared_address_merges_a_spelling_pair():
    result = hand_built({"JOHN SMITH": ["5 MAIN STREET BRONX"], "JOHN SMYTH": ["5 MAIN BRONX"]})
    assert result.canonical["JOHN SMYTH"] == result.canonical["JOHN SMITH"] and result.proposals == ()


def test_a_shared_hub_address_only_proposes():
    result = hand_built({"JOHN SMITH": ["66 MINEOLA AVENUE ROSLYN HEIGHTS"], "JOHN SMYTH": ["66 MINEOLA AVENUE"]}, ["66 MINEOLA AVENUE"])
    assert result.merges == () and "hub" in result.proposals[0].reason


@pytest.mark.parametrize("addresses,reason", [
    ({"JOHN SMITH": ["5 MAIN STREET BRONX"], "JOHN SMYTH": ["9 OTHER AVENUE BRONX"]}, "differ"),
    ({"JOHN SMITH": ["5 MAIN STREET BRONX"]}, "no business address"),
])
def test_no_shared_record_only_proposes(addresses, reason):
    result = hand_built(addresses)
    assert result.merges == () and reason in result.proposals[0].reason
