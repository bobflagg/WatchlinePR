import pytest

from watchline.pr.names import contact_name, normalize_name, office_address
from watchline.pr.owner_types import classify, is_inferred_hdfc, lot_owner_type, overrides


@pytest.mark.parametrize("name,expected", [
    ("RECLAIM ROUND II HOUSING DEVELOPMENT FUND CORPORAT", "hdfc"),
    ("GRAND APTS HOUSING DEVELOPMENT FUND CORPORATION", "hdfc"),
    ("MT SHARON HDFC", "hdfc"),
    ("34 LYNCREST LLC", "llc"),
    ("3187 GRAND CONCOURSE AVENUE, LLC", "llc"),
    ("GADNAD, LLC BY GODFRED A. DARKWA, PRESIDENT", "llc"),
    ("KHAN, ABDUL", "individual"),
    ("WDJ REALTY III CORP.", "company"),
    ("THE CITY OF NEW YORK", "public"),
    ("NEW YORK CITY HOUSING PRESERVATION AND DEVELOPMENT", "public"),
    ("NYCB MORTGAGE COMPANY", "lender"),
    ("182ND STREET HOUSINGDEVELOMENT FUND CORP", "hdfc"),
    ("21 WEST MOSHOLU HSNGDEV", "hdfc"),
    ("2172 ANTHONY AVENUEHOUSING DEVEL FUND CORP", "hdfc"),
    ("260 E 194 ST HSG DEVFND", "hdfc"),
    ("2789 VALENTINE A/HS/DEV", "hdfc"),
    ("RENEWAL HSNG DVLPMNTETC", "hdfc"),
    ("METRO PARK HOUSING DEVELOPMENT", "hdfc"),
    ("MARTINEZ BIBI F", "unknown"),  # reviewed by Bob 2026-12-21: ownership unresolved
    ("2690 94 98 BRIGGS AVE HS", "hdfc"),  # reviewed by Bob 2026-12-21 (owner_type_overrides.csv)
    ("CONCOURSE HOUSE HSNGETC", "nonprofit"),  # reviewed by Bob 2026-12-21
    ("365 EAST 209TH ST ETC", "hdfc"),  # reviewed by Bob 2026-12-21
    ("100 EXAMPLE ST ETC", "unknown"),  # truncated name, not reviewed: never guess
    ("FORDHAM-BEDFORD HOUSING CORPORATION", "nonprofit"),
    ("NYC HOUSING DEVELOPMENT CORPORATION", "public"),
    ("", "unknown"),
])
def test_classify(name, expected):
    assert classify(name) == expected


def test_lot_owner_type_combinations():
    assert lot_owner_type(set()) == "no_deed"
    assert lot_owner_type({"hdfc", "llc"}) == "hdfc_plus_llc"
    assert lot_owner_type({"hdfc"}) == "hdfc"
    assert lot_owner_type({"llc"}) == "llc"
    assert lot_owner_type({"company", "individual"}) == "company"


def test_normalize_helpers():
    assert normalize_name("Nicolas  Benhammou,") == "NICOLAS BENHAMMOU"
    assert contact_name({"corporationname": None, "firstname": "Arben", "lastname": "Mitaj"}) == "ARBEN MITAJ"
    assert contact_name({"corporationname": "34 Lyncrest LLC", "firstname": "x", "lastname": "y"}) == "34 LYNCREST LLC"
    row = {"businesshousenumber": "174", "businessstreetname": "EAST 206TH STREET", "businessapartment": "2", "businesscity": "Bronx"}
    assert office_address(row) == "174 EAST 206TH STREET BRONX"
    assert office_address({"businesshousenumber": None, "businessstreetname": None, "businesscity": ","}) == ""


def test_inferred_hdfc_is_reported_only_for_loose_matches():
    assert is_inferred_hdfc("2075 WALTON AVE HSNGDEV")  # not reviewed yet
    assert not is_inferred_hdfc("21 WEST MOSHOLU HSNGDEV")  # reviewed by Bob 2026-12-21
    assert not is_inferred_hdfc("RECLAIM HOUSING DEVELOPMENT FUND CORPORATION")
    assert not is_inferred_hdfc("34 LYNCREST LLC")


def test_office_address_unifies_city_spellings():
    a = {"businesshousenumber": "2751", "businessstreetname": "GRAND CONCOURSE", "businesscity": "BRONX"}
    b = {"businesshousenumber": "2751", "businessstreetname": "GRAND CONCOURSE", "businesscity": "BX"}
    assert office_address(a) == office_address(b) == "2751 GRAND CONCOURSE BRONX"


def test_reviewed_overrides_load_with_evidence_and_are_not_inferred():
    assert overrides()["2690 94 98 BRIGGS AVE HS"] == "hdfc"
    assert not is_inferred_hdfc("2690 94 98 BRIGGS AVE HS")
