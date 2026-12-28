"""Collector: shared-address warnings for the landlord nodes' business addresses (Neo4j, read-only).

An address several unrelated landlord groups use (a management office, an agent, a mail drop) says little about
common ownership. Two kinds are reported, both as negative-tier context items:
  * masked: the pipeline's own shared-office list marks the address (the graph skips address edges there);
  * multi_name (DRAFT rule, Bob to confirm): an unmasked address that at least HUB_MIN_SURNAMES different people
    in this portfolio list, for example 66 Mineola Ave in Case 2.
Counts of how many portfolios use an address are graph-wide. Never a finding about ownership by itself.
"""

from __future__ import annotations

from collections import defaultdict
from difflib import SequenceMatcher
from dataclasses import dataclass
from typing import Any, Callable

from watchline.pr import queries
from watchline.pr.collectors.load_portfolio import Portfolio
from watchline.pr.collectors.scope_ad import Scope
from watchline.pr.ledger import Ledger
from watchline.pr.names import nice_case, normalize_name, street_prefix
from watchline.pr.owner_types import classify

RunCypher = Callable[[queries.Query, dict[str, Any]], list[dict[str, Any]]]
HUB_MIN_SURNAMES = 5  # draft threshold; see module docstring


@dataclass(frozen=True)
class Hub:
    address: str                  # street part, e.g. "2751 GRAND CONCOURSE"
    kind: str                     # "masked" or "multi_name"
    lots: tuple[str, ...]
    names: tuple[str, ...]        # landlord names in this portfolio at the address
    portfolios: int               # Watchline portfolios graph-wide that list the address


@dataclass(frozen=True)
class AddressFindings:
    hubs: dict[str, Hub]          # street address -> Hub (only addresses flagged as hubs)
    addresses: dict[str, tuple[str, ...]]  # street address -> lots, for every address (hub or not)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _surname(name: str) -> str | None:
    """Last word of a person-like name; None for companies and anything not typed as an individual."""
    n = normalize_name(name)
    return n.split()[-1] if n and classify(n) == "individual" else None


def distinct_surnames(surnames: set[str]) -> int:
    """How many different surnames, counting close spellings (Maguizo / Maiguzo) once."""
    kept: list[str] = []
    for s in sorted(surnames):
        if not any(SequenceMatcher(None, s, k).ratio() >= 0.85 for k in kept):
            kept.append(s)
    return len(kept)


def collect_address_hubs(run_cypher: RunCypher, portfolio: Portfolio, scope: Scope, ledger: Ledger) -> AddressFindings:
    in_ad = set(scope.in_ad)
    groups: dict[str, dict[str, Any]] = defaultdict(lambda: {"names": set(), "lots": set(), "masked": False})
    for node in portfolio.landlords:
        prefix = street_prefix(node.business_address)
        if not prefix:
            continue
        g = groups[prefix]
        g["names"].add(normalize_name(node.name))
        g["lots"].update(node.bbls)
        g["masked"] = g["masked"] or bool(node.is_masked)

    usage = {r["pre"]: r for r in run_cypher(queries.ADDRESS_USAGE, {"prefixes": sorted(groups)})} if groups else {}

    hubs: dict[str, Hub] = {}
    for prefix, g in sorted(groups.items()):
        row = usage.get(prefix, {})
        masked = g["masked"] or (row.get("maskedRows") or 0) > 0
        surnames = {s for s in (_surname(n) for n in g["names"]) if s}
        lots = tuple(sorted(g["lots"]))
        names = tuple(sorted(g["names"]))
        n_portfolios = int(row.get("portfolios") or 0)
        if masked:
            kind = "masked"
            claim = (f"{nice_case(prefix)} is on the pipeline's list of shared addresses (management offices, agents and "
                     f"mail drops); {_plural(n_portfolios, 'Watchline portfolio lists', 'Watchline portfolios list')} it. "
                     f"A link through this address is not evidence of one owner.")
        elif distinct_surnames(surnames) >= HUB_MIN_SURNAMES:
            kind = "multi_name"
            claim = (f"{nice_case(prefix)} is listed by {distinct_surnames(surnames)} people with different surnames in this portfolio, so it "
                     f"may be a postal-address hub that several landlord groups use. A link through this address is weak.")
        else:
            continue
        hubs[prefix] = Hub(prefix, kind, lots, names, n_portfolios)
        ledger.add(
            kind="address_hub", claim=claim, role="context", tier="negative",
            source="Neo4j Landlord nodes (businessAddress, isMasked)", query_id=queries.ADDRESS_USAGE.id,
            lots=lots, in_ad=[b for b in lots if b in in_ad], entities=names[:8],
        )

    return AddressFindings(hubs=hubs, addresses={a: tuple(sorted(g["lots"])) for a, g in groups.items()})
