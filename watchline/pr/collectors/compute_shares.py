"""Derived step: shares of the district's lots by owner entity, named person, agent office, agent and owner type.

No database, no LLM. Uses the collectors' findings and resolve_entities' canonical names. Every share is a ledger item
(kind "share", tier "none": a share is a number, not evidence by itself). The rubric reads the Shares object; the report
cites the ledger items. Denominator is always the lots in the report's Assembly District.
"""

from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher
from dataclasses import dataclass

from watchline.pr import queries
from watchline.pr.collectors.deeds import DeedFindings
from watchline.pr.collectors.hpd_roles import HpdFindings
from watchline.pr.collectors.load_portfolio import Portfolio
from watchline.pr.collectors.resolve_entities import ResolvedEntities, abbreviation_key
from watchline.pr.collectors.scope_ad import Scope
from watchline.pr.ledger import Ledger
from watchline.pr.names import address_key, nice_case, normalize_name
from watchline.pr.owner_types import NETWORK_TYPES, TYPE_NAMES, classify

DERIVED = "derived"
SOURCE = "Computed in this run from HPD registrations and ACRIS deeds (see the cited items)"
TOP = 3
OUTSIDE_PAUSE_SHARE = 0.20  # rubric-thresholds.md: pause when at least 20% of district lots have an outside latest deed owner
# Words that carry no identity when two owner names are compared (the same HDFC is written many ways on deeds and in HPD).
_FILLER = {
    "HOUSING", "HOUSINGDEVELOPMENT", "DEVELOPMENT", "FUND", "FUNC", "CORP", "CORPORATION", "CO", "COMPANY", "INC", "HDFC",
    "LLC", "LP", "L", "P", "HSNG", "HSG", "DEV", "DEVEL", "DVL", "THE", "OF", "ETC", "PLACE", "CP",
}


_DIRECTIONS = {"W": "WEST", "E": "EAST", "N": "NORTH", "S": "SOUTH"}


def _identity_words(name: str) -> list[str]:
    glued = re.sub(r"(AVENUE|STREET|AVE|PLACE)(HOUSING|HSNG|HSG)", r"\1 \2", name)  # deeds run these words together
    glued = re.sub(r"\b(\d+)([NSEW])\b", r"\1 \2", glued)                           # '100E 182ND' is '100 E 182ND'
    words = [_DIRECTIONS.get(re.sub(r"^(\d+)(ST|ND|RD|TH)$", r"\1", t), re.sub(r"^(\d+)(ST|ND|RD|TH)$", r"\1", t))
             for t in abbreviation_key(glued).replace("-", " ").split()]
    return [t for t in words if t not in _FILLER]


def _nested(small: list[str], big: list[str]) -> bool:
    """Every word of `small` is in `big`, allowing a one-letter typo in longer words (FORHAM / FORDHAM)."""
    return all(any(w == x or (len(w) >= 5 and SequenceMatcher(None, w, x).ratio() >= 0.85) for x in big) for w in small)


def related_names(a: str, b: str) -> bool:
    """Two owner names that name the same owner family: the words left after removing filler words nest
    ('UNITED NEIGHBORS' and 'UNITED NEIGHBORS HOUSING DEVELOPMENT FUND CO INC'; 'CRESTON HILLS 26 LLC' and
    'CRESTON HILLS PLACE 26 LLC')."""
    wa, wb = _identity_words(a), _identity_words(b)
    return bool(wa) and bool(wb) and (_nested(wa, wb) or _nested(wb, wa))


@dataclass(frozen=True)
class Share:
    name: str
    lots: tuple[str, ...]      # district lots only
    count: int
    share: float               # count / district lots


@dataclass(frozen=True)
class FlaggedLot:
    bbl: str
    owners: tuple[str, ...]    # latest deed owners


@dataclass(frozen=True)
class Shares:
    district_lots: tuple[str, ...]
    entities: tuple[Share, ...]               # owner entities (HPD owner, else latest deed owner), biggest first
    entity_types: dict[str, str]              # entity -> owner type
    principals: tuple[Share, ...]             # head officers and individual owners
    agent_offices: tuple[Share, ...]
    agents: tuple[Share, ...]
    owner_types: dict[str, tuple[str, ...]]   # latest-deed owner type -> district lots
    network_share: float                      # hdfc + nonprofit + public lots / district lots
    flags: dict[str, tuple[FlaggedLot, ...]]  # "llc" and "hdfc_plus_llc" lots, listed separately in the report
    outside: tuple[FlaggedLot, ...]           # district lots whose latest deed owner is outside the landlord group
    outside_share: float
    outside_unchecked: tuple[str, ...] = ()   # district lots with a deed but no HPD owner: cannot be compared

    @property
    def n(self) -> int:
        return len(self.district_lots)


def _shares(groups: dict[str, set[str]], district: set[str], n: int) -> tuple[Share, ...]:
    out = []
    for name, lots in groups.items():
        inside = tuple(sorted(lots & district))
        if inside:
            out.append(Share(name, inside, len(inside), len(inside) / n))
    return tuple(sorted(out, key=lambda s: (-s.count, s.name)))


def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def compute_shares(
    portfolio: Portfolio, scope: Scope, deeds: DeedFindings, hpd: HpdFindings, resolved: ResolvedEntities, ledger: Ledger
) -> Shares:
    district = set(scope.in_ad)
    n = len(district)
    canon = lambda name: resolved.canonical.get(normalize_name(name), normalize_name(name))  # noqa: E731
    if n == 0:
        return Shares((), (), {}, (), (), (), {}, 0.0, {}, (), 0.0)

    # owner entity per district lot: the HPD corporate owner, else the latest deed owner
    entity_lots: dict[str, set[str]] = defaultdict(set)
    lot_entities: dict[str, set[str]] = {}
    for bbl in sorted(district):
        names = {canon(x) for x in hpd.owner_companies.get(bbl, ())} or {canon(x) for x in deeds.latest[bbl].owners}
        names = names or {"(no owner on record)"}
        lot_entities[bbl] = names
        for name in names:
            entity_lots[name].add(bbl)
    entities = _shares(entity_lots, district, n)
    entity_types = {s.name: classify(s.name) for s in entities}

    def merged(groups: dict[str, frozenset[str]]) -> dict[str, set[str]]:
        """Group names that are the same after merging and legal-form spelling ('CORP' / 'CORPORATION')."""
        keyed: dict[str, set[str]] = defaultdict(set)
        names: dict[str, dict[str, int]] = defaultdict(dict)
        for name, bbls in groups.items():
            c = canon(name)
            key = abbreviation_key(c)
            keyed[key].update(bbls)
            names[key][c] = len(bbls)
        return {max(names[k], key=lambda c: (names[k][c], c)): v for k, v in keyed.items()}

    principals = _shares(merged(hpd.principals), district, n)
    agents = _shares(merged(hpd.agents), district, n)
    office_groups: dict[str, set[str]] = defaultdict(set)
    office_names: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for addr, bbls in hpd.agent_offices.items():
        key = address_key(addr)
        office_groups[key].update(bbls)
        office_names[key][addr] += len(bbls)
    display = {k: max(v, key=lambda a: (v[a], a)) for k, v in office_names.items()}
    agent_offices = tuple(
        Share(display[s.name], s.lots, s.count, s.share) for s in _shares(office_groups, district, n)
    )

    owner_types: dict[str, list[str]] = defaultdict(list)
    for bbl in sorted(district):
        owner_types[deeds.latest[bbl].owner_type].append(bbl)
    owner_types_t = {k: tuple(v) for k, v in sorted(owner_types.items(), key=lambda kv: (-len(kv[1]), kv[0]))}
    network_lots = [b for t in NETWORK_TYPES for b in owner_types.get(t, ())]
    network_share = len(network_lots) / n

    flags = {
        kind: tuple(FlaggedLot(b, deeds.latest[b].owners) for b in owner_types.get(kind, ()))
        for kind in ("llc", "hdfc_plus_llc") if owner_types.get(kind)
    }

    # "outside the group": the latest deed owner is not one of the portfolio's own owners, people or landlord names
    group = {canon(x) for names in hpd.owner_companies.values() for x in names}
    group |= {canon(x) for x in hpd.principals} | {canon(x.name) for x in portfolio.landlords}
    outside, unchecked = [], []
    for bbl in sorted(district):
        latest = deeds.latest[bbl]
        if latest.owner_type == "no_deed":
            continue
        owners = {canon(x) for x in latest.owners}
        if owners & group:
            continue
        if not hpd.owner_companies.get(bbl):
            unchecked.append(bbl)  # no HPD owner to compare the deed with
            continue
        if any(related_names(o, g) for o in owners for g in (canon(x) for x in hpd.owner_companies[bbl])):
            continue  # the deed spells this lot's HPD owner differently ('...HOUSING DEVELOPMENT FUND CORP' / HPD's short name)
        outside.append(FlaggedLot(bbl, latest.owners))
    outside_share = len(outside) / n

    _write_items(ledger, scope, n, entities, entity_types, principals, agent_offices, agents, owner_types_t,
                 network_share, flags, tuple(outside), outside_share)
    return Shares(
        tuple(sorted(district)), entities, entity_types, principals, agent_offices, agents, owner_types_t,
        network_share, flags, tuple(outside), outside_share, tuple(unchecked),
    )


def _write_items(ledger, scope, n, entities, entity_types, principals, agent_offices, agents, owner_types,
                 network_share, flags, outside, outside_share) -> None:
    def add(claim: str, role: str, lots, entities_=(), supports=()) -> None:
        lots = tuple(sorted(lots))
        ledger.add(kind="share", claim=claim, role=role, tier="none", source=SOURCE, query_id=DERIVED, lots=lots,
                   in_ad=lots, entities=entities_, supports=supports)

    def support_ids(kind: str, name: str) -> list[str]:
        return [i.id for i in ledger.items if i.kind == kind and name in i.entities]

    in_district = f"of the {n} lots in the district"
    add(f"{_plural(len(entities), 'owner entity holds', 'owner entities hold')} the {n} district lots "
        f"(largest: {entities[0].name}, {entities[0].count} {in_district}, {_pct(entities[0].share)}).",
        "ownership", {b for s in entities for b in s.lots}, [s.name for s in entities[:6]])
    for s in entities[:TOP]:
        if s.count >= 2:
            add(f"{s.name} ({TYPE_NAMES.get(entity_types[s.name], entity_types[s.name])}) is the owner on record for {s.count} {in_district} ({_pct(s.share)}).",
                "ownership", s.lots, [s.name], support_ids("deed", s.name))
    for s in principals[:TOP]:
        add(f"{s.name} is a head officer or individual owner for {s.count} {in_district} ({_pct(s.share)}).",
            "ownership", s.lots, [s.name], support_ids("hpd_role", s.name))
    for s in agent_offices[:TOP]:
        add(f"One agent office, {nice_case(s.name)}, serves {s.count} {in_district} ({_pct(s.share)}).",
            "operation", s.lots, [], support_ids("agent_office", ""))
    for s in agents[:TOP]:
        add(f"{s.name} is the registered agent for {s.count} {in_district} ({_pct(s.share)}).",
            "operation", s.lots, [s.name], support_ids("hpd_role", s.name))
    parts = ", ".join(f"{len(v)} {TYPE_NAMES.get(k, k)}" for k, v in owner_types.items())
    add(f"Latest deed owner types across the {n} district lots: {parts}. HDFC, nonprofit and public owners hold "
        f"{_pct(network_share)}.", "owner_type", {b for v in owner_types.values() for b in v})
    for kind, lots in flags.items():
        word = "an LLC" if kind == "llc" else "an HDFC together with an LLC"
        add(f"{_plural(len(lots), 'district lot has', 'district lots have')} {word} as the latest deed owner "
            f"and {'is' if len(lots) == 1 else 'are'} listed separately.", "owner_type", [f.bbl for f in lots],
            sorted({o for f in lots for o in f.owners})[:8])
    if outside:
        add(f"{_plural(len(outside), 'district lot has', 'district lots have')} a latest deed owner outside this landlord "
            f"group ({_pct(outside_share)} {in_district}).", "ownership", [f.bbl for f in outside],
            sorted({o for f in outside for o in f.owners})[:8])
