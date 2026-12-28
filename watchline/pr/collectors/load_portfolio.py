"""Collector 1: the portfolio's lots, landlord nodes and graph edges (Neo4j, read-only)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from watchline.pr import queries

RunCypher = Callable[[queries.Query, dict[str, Any]], list[dict[str, Any]]]


class PortfolioNotFound(LookupError):
    pass


@dataclass(frozen=True)
class Lot:
    bbl: str
    address: str
    units: int
    building_class: str | None
    year_built: int | None


@dataclass(frozen=True)
class Landlord:
    node_id: int
    name: str
    business_address: str | None
    is_masked: bool
    bbls: tuple[str, ...]


@dataclass(frozen=True)
class Edge:
    source: int
    target: int
    edge_type: str
    weight: float | None
    in_wow: bool
    in_watchline: bool


@dataclass(frozen=True)
class Portfolio:
    portfolio_id: str
    lots: tuple[Lot, ...]
    landlords: tuple[Landlord, ...]
    edges: tuple[Edge, ...]
    warnings: tuple[str, ...]


def load_portfolio(run_cypher: RunCypher, portfolio_id: str) -> Portfolio:
    params = {"portfolio_id": portfolio_id}
    lot_rows = run_cypher(queries.PORTFOLIO_LOTS, params)
    landlord_rows = run_cypher(queries.PORTFOLIO_LANDLORDS, params)
    edge_rows = run_cypher(queries.PORTFOLIO_EDGES, params)
    if not lot_rows or not landlord_rows:
        raise PortfolioNotFound(f"no Watchline portfolio {portfolio_id!r} (or it has no lots or landlords)")

    lots = tuple(
        Lot(r["bbl"], r["address"] or "", int(r["unitsRes"] or 0), r.get("buildingClass"), r.get("yearBuilt"))
        for r in lot_rows
    )
    landlords = tuple(
        Landlord(r["nodeId"], r["name"], r.get("businessAddress"), bool(r.get("isMasked")), tuple(r["bbls"]))
        for r in landlord_rows
    )
    edges = tuple(
        Edge(r["source"], r["target"], r["edgeType"], r.get("weight"), bool(r.get("inWow")), bool(r.get("inWatchline")))
        for r in edge_rows
    )

    warnings: list[str] = []
    lot_ids = {lot.bbl for lot in lots}
    covered = {b for ll in landlords for b in ll.bbls}
    for bbl in sorted(lot_ids - covered):
        warnings.append(f"lot {bbl} is in the portfolio but no landlord node covers it")
    for bbl in sorted(covered - lot_ids):
        warnings.append(f"landlord covers {bbl}, which is not a lot of this portfolio")
    return Portfolio(portfolio_id, lots, landlords, edges, tuple(warnings))
