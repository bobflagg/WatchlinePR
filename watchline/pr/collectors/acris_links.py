"""Collector: loans and agreements that cover several of the portfolio's lots (Postgres, ACRIS, read-only).

A mortgage, a mortgage agreement or an assignment of leases and rents that names two or more of the lots at once ties
those lots together through one financing. When several borrower names appear together on such documents, the
borrowers shared one loan: strong evidence of operation (and a lead on ownership), because a blanket loan is
usually made to borrowers who act together. A single borrower on a multi-lot document is a medium link. Lenders are named in the
claim but are not evidence: one bank lends to many unrelated owners. Parties are read from party 1 only, and only for
document types where party 1 is the borrower (see queries.ACRIS_PARTIES).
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
from watchline.pr.owner_types import classify

RunSql = Callable[[queries.Query, dict[str, Any]], list[dict[str, Any]]]
BORROWER_DOCTYPES = {"MTGE", "AGMT", "AL&R"}  # party 1 is usually the borrower
# Real data: some agreements list the lender or a city agency as party 1, so names typed as these never count as borrowers.
NOT_BORROWERS = {"lender", "public"}
MAX_ITEMS = 15
SOURCE_LIST_LIMIT = 5


@dataclass(frozen=True)
class FinancingCluster:
    borrowers: tuple[str, ...]
    lots: tuple[str, ...]
    documents: tuple[str, ...]
    first: str | None
    last: str | None


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _components(docs: dict[str, set[str]]) -> list[tuple[set[str], set[str]]]:
    """Group borrower names that appear together on any document. Returns (names, document ids) pairs."""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for names in docs.values():
        ordered = sorted(names)
        for other in ordered[1:]:
            parent[find(other)] = find(ordered[0])
        if ordered:
            find(ordered[0])
    groups: dict[str, tuple[set[str], set[str]]] = {}
    for doc_id, names in docs.items():
        if not names:
            continue
        root = find(sorted(names)[0])
        entry = groups.setdefault(root, (set(), set()))
        entry[0].update(names)
        entry[1].add(doc_id)
    return list(groups.values())


def collect_acris_links(run_sql: RunSql, portfolio: Portfolio, scope: Scope, ledger: Ledger) -> tuple[FinancingCluster, ...]:
    bbls = [lot.bbl for lot in portfolio.lots]
    in_ad = set(scope.in_ad)
    docs = run_sql(queries.ACRIS_SHARED_DOCS, {"bbls": bbls, "doctypes": list(queries.ACRIS_FINANCING_DOCTYPES)})
    if not docs:
        return ()
    by_id = {d["documentid"]: d for d in docs}
    parties = run_sql(queries.ACRIS_PARTIES, {"documentids": sorted(by_id)})

    borrowers: dict[str, set[str]] = defaultdict(set)
    lenders: dict[str, set[str]] = defaultdict(set)
    for row in parties:
        doc = by_id.get(row["documentid"])
        name = normalize_name(row["name"])
        if not doc or not name:
            continue
        if int(row["partytype"]) == 1 and doc["doctype"] in BORROWER_DOCTYPES and classify(name) not in NOT_BORROWERS:
            borrowers[row["documentid"]].add(name)
        elif int(row["partytype"]) == 2 and doc["doctype"] in BORROWER_DOCTYPES:
            lenders[row["documentid"]].add(name)

    clusters: list[FinancingCluster] = []
    for names, doc_ids in _components({d: borrowers.get(d, set()) for d in by_id if d in borrowers}):
        lots = sorted({b for d in doc_ids for b in by_id[d]["bbls"]})
        if len(lots) < 2:
            continue
        dates = sorted(str(by_id[d]["docdate"])[:10] for d in doc_ids if by_id[d].get("docdate"))
        clusters.append(FinancingCluster(
            tuple(sorted(names)), tuple(lots), tuple(sorted(doc_ids)), dates[0] if dates else None,
            dates[-1] if dates else None,
        ))
    # Clusters that touch the district come first, so the cap never hides the ones the verdict uses.
    clusters.sort(key=lambda c: (not any(b in in_ad for b in c.lots), -len(c.borrowers), -len(c.lots), c.borrowers))

    for c in clusters[:MAX_ITEMS]:
        lender_names = sorted({n for d in c.documents for n in lenders.get(d, ())})
        lender_text = f" Lenders named: {', '.join(lender_names[:3])}." if lender_names else ""
        span = f" ({c.first[:4]} to {c.last[:4]})" if c.first and c.last and c.first[:4] != c.last[:4] else \
            f" ({c.first[:4]})" if c.first else ""
        shown = ", ".join(c.borrowers[:6]) + (f" and {len(c.borrowers) - 6} more" if len(c.borrowers) > 6 else "")
        if len(c.borrowers) >= 2:
            claim = (f"{shown} appear together as borrowers on {_plural(len(c.documents), 'loan or agreement document', 'loan or agreement documents')} "
                     f"covering {_plural(len(c.lots), 'lot', 'lots')} of this portfolio together{span}.{lender_text}")
            tier = "strong"
        else:
            claim = (f"{shown} is the borrower on {_plural(len(c.documents), 'loan or agreement document', 'loan or agreement documents')} "
                     f"covering {_plural(len(c.lots), 'lot', 'lots')} of this portfolio together{span}.{lender_text}")
            tier = "medium"
        ids = sorted(c.documents)
        more = f" (and {len(ids) - SOURCE_LIST_LIMIT} more)" if len(ids) > SOURCE_LIST_LIMIT else ""
        ledger.add(
            kind="acris_link", claim=claim, role="operation", tier=tier,
            source=f"ACRIS documents: {', '.join(ids[:SOURCE_LIST_LIMIT])}{more}", query_id=queries.ACRIS_SHARED_DOCS.id,
            lots=c.lots, in_ad=[b for b in c.lots if b in in_ad], entities=c.borrowers[:8], source_date=c.last,
        )
    if len(clusters) > MAX_ITEMS:
        ledger.add(
            kind="context", claim=f"Not shown: {len(clusters) - MAX_ITEMS} smaller shared-financing groups.",
            role="context", tier="none", source="ACRIS", query_id=queries.ACRIS_SHARED_DOCS.id,
        )
    return tuple(clusters)
