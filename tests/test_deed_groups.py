"""Deed groups, and the 'several owner groups' verdict, on a hand-built copy of the 10594-1 shape."""

from watchline.pr.collectors.compute_shares import Share
from watchline.pr.collectors.deed_groups import collect_deed_groups
from watchline.pr.collectors.deeds import DeedFindings, LatestDeed
from watchline.pr.collectors.resolve_entities import ResolvedEntities
from watchline.pr.collectors.scope_ad import Scope
from watchline.pr.ledger import Ledger


def deed(bbl, doc, owner, grantors=()):
    return LatestDeed(bbl, doc, "DEED", "2022-08-05", None, (owner,), tuple(grantors), "llc")


def build():
    d = {
        "1": deed("1", "2022080500001001", "CAP ONE LLC", ["QUAIL RIDGE PROPERTY OWNER LLC"]),
        "2": deed("2", "2022080500001002", "CAP TWO LLC", ["QUAIL RIDGE PROPERTY OWNER LLC"]),
        "3": deed("3", "2022080500001003", "CAP THREE LLC", ["SOMEONE ELSE LLC"]),
        "4": deed("4", "2026061600701002", "MF BLUE VALLEY APARTMENTS LLC", ["FANNIE MAE"]),
        "5": deed("5", "2026081900759002", "MF BLUE VALLEY APARTMENTS LLC", ["FANNIE MAE"]),
        "6": deed("6", "2024010100000001", "ESOR LLC", ["OLD OWNER LLC"]),
    }
    scope = Scope("86", tuple(sorted(d)), (), ())
    deeds = DeedFindings(latest=d, unreviewed=(), inferred_hdfc=(), same_day={})
    return scope, deeds, ResolvedEntities({}, (), ())


def test_lots_split_into_the_three_groups():
    scope, deeds, resolved = build()
    ledger = Ledger()
    groups = collect_deed_groups(scope, deeds, resolved, ledger)
    assert [g.lots for g in groups.groups] == [("1", "2", "3"), ("4", "5"), ("6",)]
    assert len(groups.multi) == 2
    claims = " ".join(i.claim for i in ledger.items)
    assert "tied together by their latest deeds" in claims and "same submission" not in claims
    assert "deeds filed together in one submission" in claims and "the same latest owner" in claims
    assert "FANNIE MAE" not in claims                      # a lender or agency seller is not a tie


def test_a_city_agency_seller_does_not_tie_lots():
    scope, deeds, resolved = build()
    for b in ("4", "5"):
        deeds.latest[b] = deed(b, "2020010100000001" if b == "4" else "2021010100000001", f"OWNER {b} LLC", ["NYC HOUSING PRESERVATION AND DEVELOPMENT"])
    groups = collect_deed_groups(scope, deeds, resolved, Ledger())
    assert ("4",) in [g.lots for g in groups.groups] and ("5",) in [g.lots for g in groups.groups]
