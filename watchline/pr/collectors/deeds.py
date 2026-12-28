"""Collector: the latest deed of each lot, its owners and owner types (Neo4j, read-only).

One ledger item per distinct latest owner entity (kind "deed") and one per owner type (kind "owner_type").
Owner type counts feed the rubric's "network of separate owners" test; a lot with HDFC and LLC grantees together
gets its own type, "hdfc_plus_llc", and is flagged for a person to look at.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable

from watchline.pr import queries
from watchline.pr.collectors.load_portfolio import Portfolio
from watchline.pr.collectors.scope_ad import Scope
from watchline.pr.ledger import Ledger
from watchline.pr.names import normalize_name
from watchline.pr.owner_types import NETWORK_TYPES, classify, is_inferred_hdfc, lot_owner_type, overrides

RunCypher = Callable[[queries.Query, dict[str, Any]], list[dict[str, Any]]]
SOURCE_LIST_LIMIT = 5


@dataclass(frozen=True)
class LatestDeed:
    bbl: str
    document_id: str | None
    doc_type: str | None
    recorded: str | None
    amount: float | None
    owners: tuple[str, ...]          # normalized grantee names
    grantors: tuple[str, ...]
    owner_type: str                  # per lot, see owner_types.lot_owner_type


@dataclass(frozen=True)
class DeedFindings:
    latest: dict[str, LatestDeed]    # bbl -> latest deed ("no_deed" lots have owners == ())
    unreviewed: tuple[str, ...]      # owner names typed only "company", "individual" or "unknown": a person should look
    inferred_hdfc: tuple[str, ...]   # names typed HDFC by the loose abbreviation pattern only: a person should check
    same_day: dict[tuple[str, str], frozenset[str]]   # (bbl, recorded date) -> every grantee and grantor name that day


def _source(ids: list[str]) -> str:
    shown = ", ".join(ids[:SOURCE_LIST_LIMIT])
    more = f" (and {len(ids) - SOURCE_LIST_LIMIT} more)" if len(ids) > SOURCE_LIST_LIMIT else ""
    return f"ACRIS deed documents: {shown}{more}"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def collect_deeds(
    run_cypher: RunCypher, portfolio: Portfolio, scope: Scope, ledger: Ledger
) -> DeedFindings:
    rows = run_cypher(queries.PORTFOLIO_DEEDS, {"portfolio_id": portfolio.portfolio_id})
    by_lot: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_lot[row["bbl"]].append(row)

    in_ad = set(scope.in_ad)
    latest: dict[str, LatestDeed] = {}
    unreviewed: set[str] = set()
    inferred: set[str] = set()
    for lot in portfolio.lots:
        deeds = by_lot.get(lot.bbl, [])
        if not deeds:
            latest[lot.bbl] = LatestDeed(lot.bbl, None, None, None, None, (), (), "no_deed")
            continue
        d = max(deeds, key=lambda r: (r.get("recordedDate") or "", r.get("documentId") or ""))
        owners = tuple(sorted({normalize_name(g) for g in d["grantees"] if normalize_name(g)}))
        types = {classify(g) for g in owners}
        unreviewed |= {g for g in owners if classify(g) in {"company", "individual", "unknown"} and normalize_name(g) not in overrides()}
        inferred |= {g for g in owners if is_inferred_hdfc(g)}
        latest[lot.bbl] = LatestDeed(
            lot.bbl, d.get("documentId"), d.get("docType"), d.get("recordedDate"), d.get("amount"), owners,
            tuple(sorted({normalize_name(g) for g in d["grantors"] if normalize_name(g)})), lot_owner_type(types),
        )

    # one "deed" item per distinct latest owner entity
    lots_by_owner: dict[str, list[LatestDeed]] = defaultdict(list)
    for deed in latest.values():
        for owner in deed.owners:
            lots_by_owner[owner].append(deed)
    for owner, deeds in sorted(lots_by_owner.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        lots = sorted(d.bbl for d in deeds)
        ids = [d.document_id for d in deeds if d.document_id]
        dates = [d.recorded for d in deeds if d.recorded]
        span = "" if not dates else (
            f", recorded {min(dates)}" if min(dates) == max(dates) else f", recorded {min(dates)} to {max(dates)}"
        )
        ledger.add(
            kind="deed",
            claim=f"{owner} holds the latest deed of {_plural(len(lots), 'lot', 'lots')}{span}.",
            role="ownership", tier="strong" if len(lots) >= 2 else "none",
            source=_source(ids), query_id=queries.PORTFOLIO_DEEDS.id, lots=lots,
            in_ad=[b for b in lots if b in in_ad], entities=[owner], source_date=max(dates) if dates else None,
        )

    # one "owner_type" item per type
    lots_by_type: dict[str, list[LatestDeed]] = defaultdict(list)
    for deed in latest.values():
        lots_by_type[deed.owner_type].append(deed)
    for otype, deeds in sorted(lots_by_type.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        lots = sorted(d.bbl for d in deeds)
        ids = [d.document_id for d in deeds if d.document_id]
        dates = [d.recorded for d in deeds if d.recorded]
        names = sorted({o for d in deeds for o in d.owners})
        if otype == "no_deed":
            ledger.add(
                kind="check", claim=f"No deed found in the graph for {_plural(len(lots), 'lot', 'lots')}.",
                role="context", tier="none", source="ACRIS deeds in the graph", query_id=queries.PORTFOLIO_DEEDS.id,
                lots=lots, in_ad=[b for b in lots if b in in_ad], outcome="none_found",
            )
            continue
        tier = "negative" if otype in NETWORK_TYPES else "none"
        note = " (needs a person's look: HDFC and LLC on the same deed)" if otype == "hdfc_plus_llc" else ""
        ledger.add(
            kind="owner_type",
            claim=f"The latest deed owner is of type {otype} for {_plural(len(lots), 'lot', 'lots')}{note}.",
            role="owner_type", tier=tier, source=_source(ids), query_id=queries.PORTFOLIO_DEEDS.id, lots=lots,
            in_ad=[b for b in lots if b in in_ad], entities=names[:10], source_date=max(dates) if dates else None,
        )
    same_day: dict[tuple[str, str], set[str]] = defaultdict(set)
    for bbl, lot_deeds in by_lot.items():
        for d in lot_deeds:
            if d.get("recordedDate"):
                same_day[(bbl, str(d["recordedDate"])[:10])].update(
                    n for n in (normalize_name(x) for x in [*d["grantees"], *d["grantors"]]) if n
                )
    return DeedFindings(
        latest, tuple(sorted(unreviewed)), tuple(sorted(inferred)), {k: frozenset(v) for k, v in same_day.items()}
    )
