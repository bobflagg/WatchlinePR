"""Collector 2: which lots are in the report's Assembly District (PLUTO, read-only)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from watchline.pr import queries
from watchline.pr.collectors.load_portfolio import Portfolio
from watchline.pr.ledger import Ledger

RunSql = Callable[[queries.Query, dict[str, Any]], list[dict[str, Any]]]


@dataclass(frozen=True)
class Scope:
    ad: str
    in_ad: tuple[str, ...]          # BBLs in the district
    outside: tuple[str, ...]        # BBLs known to be in another district
    unknown: tuple[str, ...]        # BBLs PLUTO has no district for


def _norm(ad: str | int) -> str:
    return str(int(str(ad).strip()))


def scope_ad(run_sql: RunSql, portfolio: Portfolio, ad: str | int, ledger: Ledger) -> Scope:
    ad = _norm(ad)
    bbls = [lot.bbl for lot in portfolio.lots]
    rows = run_sql(queries.LOT_ASSEMBLY_DISTRICT, {"bbls": bbls})
    district: dict[str, str] = {}
    for row in rows:
        value = row.get("assem_dist")
        if value not in (None, ""):
            district[row["bbl"]] = _norm(value)

    in_ad = tuple(b for b in bbls if district.get(b) == ad)
    outside = tuple(b for b in bbls if b in district and district[b] != ad)
    unknown = tuple(b for b in bbls if b not in district)

    ledger.add(
        kind="ad_scope",
        claim=f"{len(in_ad)} of {len(bbls)} lots of portfolio {portfolio.portfolio_id} are in Assembly District {ad}.",
        role="scope", tier="none", source=f"{queries.PLUTO_VERSION}, assem_dist",
        query_id=queries.LOT_ASSEMBLY_DISTRICT.id, lots=bbls, in_ad=in_ad,
    )
    if unknown:
        ledger.add(
            kind="check",
            claim=f"PLUTO has no Assembly District for {len(unknown)} lot(s): {', '.join(unknown)}.",
            role="context", tier="none", source=f"{queries.PLUTO_VERSION}, assem_dist",
            query_id=queries.LOT_ASSEMBLY_DISTRICT.id, lots=unknown, outcome="not_in_data",
        )
    return Scope(ad, in_ad, outside, unknown)
