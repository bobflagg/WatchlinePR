"""The level scale for one map cluster (specs/rubric-thresholds.md): how well the records connect its core buildings.

No database, no LLM. Pairs of core buildings are joined by links of level 1 (one recorded owner), 2 (one operator),
3 (linked by deals) or 4 (record matching). The cluster's level is the best level at which all core buildings sit in one
connected group (the weakest link); 5 means nothing was found. Splink and company links are strength markers: they
join pairs at level 4, or at level 3 when the build's provenance checks out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

from watchline.pr.collectors.acris_links import FinancingCluster
from watchline.pr.collectors.address_hubs import AddressFindings
from watchline.pr.collectors.compute_shares import Shares
from watchline.pr.collectors.deed_groups import DeedGroups
from watchline.pr.collectors.deeds import DeedFindings
from watchline.pr.collectors.hpd_roles import HpdFindings
from watchline.pr.collectors.load_portfolio import Portfolio
from watchline.pr.collectors.provenance import ProvenanceFindings
from watchline.pr.collectors.resolve_entities import ResolvedEntities
from watchline.pr.ledger import Ledger
from watchline.pr.names import address_key
from watchline.pr.owner_types import NETWORK_TYPES

REACH_LIMIT = 20          # a person registered for more lots than this is an operator, not an owner (level 2)
SAME_DAY_SOURCE = "ACRIS deed documents recorded on the same day"

LEVEL_LABELS = {1: "One recorded owner", 2: "One operator", 3: "Linked by deals", 4: "Linked by record matching",
                5: "Nothing found"}
PARTY = {1: "owner", 2: "operator, manager or receiver", 3: "financing or transaction link", 4: "record match", 5: ""}
CAPACITY = {1: "owner", 2: "operator", 3: "financing", 4: "record_match"}
UNCONFIRMED = {
    1: "These records show the same owner; they do not show how the buildings are run.",
    2: ("A shared officer, agent or manager does not show common ownership: the same person can act for several different "
        "owners, for example as a manager or court-appointed receiver."),
    3: "These links show the buildings were bought or financed together; they do not show common ownership or who runs them.",
    4: "These links come from record matching and have not been confirmed against primary records.",
    5: "No link was found in the records checked. That does not show the buildings are unrelated.",
}
HDFC_NOTE = ("An HDFC is a co-operative housing corporation, not a private landlord. Shared officers and managers show shared "
             "leadership and management, not personal ownership or unilateral control.")


@dataclass(frozen=True)
class PairLink:
    pair: tuple[str, str]
    level: int
    key: str               # one piece of evidence; the same key on several pairs is one fact
    text: str              # what the evidence says, as a clause
    ids: tuple[str, ...] = ()
    corroborates: bool = True   # False: a lead-like link (litigation respondents) that never counts as a second, supporting link


@dataclass(frozen=True)
class LevelResult:
    core: tuple[str, ...]
    level: int
    label: str
    party: str
    detail: str
    links: tuple[PairLink, ...]
    hdfc: tuple[str, ...]            # core buildings whose latest deed owner is an HDFC
    fragile: bool                    # dropping any one piece of evidence would lower the level
    reasons: tuple[str, ...]         # ledger ids the level rests on
    outside: tuple[str, ...] = ()    # core buildings whose latest deed owner is outside the landlord group
    reach: dict[str, int] = field(default_factory=dict)   # people on the links, with their citywide lot counts


def _lots(n: int) -> str:
    return f"{n} {'lot' if n == 1 else 'lots'}"


def _connected(core: tuple[str, ...], links, level: int) -> bool:
    parent = {b: b for b in core}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for link in links:
        if link.level <= level:
            parent[find(link.pair[0])] = find(link.pair[1])
    return len({find(b) for b in core}) == 1


def level_of(core: tuple[str, ...], links) -> int:
    for level in (1, 2, 3, 4):
        if _connected(core, links, level):
            return level
    return 5


def relied_on(core: tuple[str, ...], links) -> list:
    """The links a level rests on. Respondent links count only when nothing else reaches the same level: then they are
    the level's only support (and so a fragile one); otherwise they stay in the ledger and the appendix."""
    links = list(links)
    firm = [l for l in links if l.corroborates]
    return firm if level_of(core, firm) <= level_of(core, links) else links


def _claim_ids(ledger: Ledger, kinds: tuple[str, ...], *needles: str) -> tuple[str, ...]:
    out = []
    for i in ledger.items:
        text = " ".join([i.claim, *i.entities]).upper()
        if i.kind in kinds and all(n.upper() in text for n in needles):
            out.append(i.id)
    return tuple(out)


def build_links(
    core: tuple[str, ...], portfolio: Portfolio, shares: Shares, deeds: DeedFindings, hpd: HpdFindings, hubs: AddressFindings,
    acris: tuple[FinancingCluster, ...], prov: ProvenanceFindings, groups: DeedGroups, resolved: ResolvedEntities,
    footprints: dict[str, int], ledger: Ledger, manager_footprints: dict[str, int] | None = None, litigation=None, orders=(),
) -> list[PairLink]:
    from watchline.pr.rubric import _tie  # the same plain wording the old rubric used for deed ties

    canon = lambda n: resolved.canonical.get(n, n)  # noqa: E731
    outside = {f.bbl for f in shares.outside}
    # An HDFC, nonprofit or public owner has no person behind it as owner: a shared officer there is an operator.
    no_person_owner = {b for b, d in deeds.latest.items() if d.owner_type in NETWORK_TYPES or d.owner_type == "hdfc_plus_llc"}
    hub_keys = {address_key(h) for h in hubs.hubs}
    node_lots = {n.node_id: set(n.bbls) for n in portfolio.landlords}
    links: list[PairLink] = []
    # People are merged by spelling variant (Benhammou / Benhammov); the count to test is the largest of the variants'.
    principals: dict[str, set[str]] = {}
    reach_of: dict[str, int] = {}
    for name, lots in hpd.principals.items():
        who = canon(name)
        principals.setdefault(who, set()).update(lots)
        reach_of[who] = max(reach_of.get(who, 0), footprints.get(name, len(lots)))

    # Managers are merged by spelling variant too (Fordham Bedford Housing Corp / Corporation); counts add up across the variants.
    managers: dict[str, set[str]] = {}
    manager_scale: dict[str, int] = {}
    for name, lots in hpd.manager_side.items():
        who = canon(name)
        managers.setdefault(who, set()).update(lots)
        manager_scale[who] = manager_scale.get(who, 0) + (manager_footprints or {}).get(name, 0)

    # Respondents HPD named in housing litigation, merged by spelling variant.
    respondents: dict[str, set[str]] = {}
    for name, lots in (litigation.recent.items() if litigation else ()):
        respondents.setdefault(canon(name), set()).update(lots)

    def add(a: str, b: str, level: int, key: str, text: str, ids: tuple[str, ...] = ()) -> None:
        links.append(PairLink((a, b), level, key, text, ids, not key.startswith("respondent:")))

    def between(nodes: tuple[int, int], a: str, b: str) -> bool:
        x, y = node_lots.get(nodes[0], set()), node_lots.get(nodes[1], set())
        return (a in x and b in y) or (a in y and b in x)

    for a, b in combinations(core, 2):
        da, db = deeds.latest.get(a), deeds.latest.get(b)
        # Level 1: one recorded owner
        if da and db:
            for o in {canon(x) for x in da.owners} & {canon(x) for x in db.owners}:
                add(a, b, 1, f"deedowner:{o}", f"the latest deeds name the same owner, {o}", _claim_ids(ledger, ("deed",), o))
        for o in {canon(x) for x in hpd.owner_companies.get(a, ())} & {canon(x) for x in hpd.owner_companies.get(b, ())}:
            add(a, b, 1, f"hpdowner:{o}", f"HPD lists the same owner company, {o}", _claim_ids(ledger, ("hpd_role", "deed"), o))
        # Levels 1 and 2: a named person. Reach test: a person registered for many lots is an operator.
        for name, lots in principals.items():
            if a in lots and b in lots:
                reach = max(reach_of[name], len(lots))
                ids = _claim_ids(ledger, ("hpd_role",), name)
                if reach <= REACH_LIMIT and not ({a, b} & (outside | no_person_owner)):
                    add(a, b, 1, f"person:{name}", f"HPD lists {name} as head officer or individual owner of their owner companies", ids)
                else:
                    add(a, b, 2, f"person:{name}", f"HPD lists {name} as head officer or individual owner of their owner companies, "
                        f"and for {_lots(reach)} citywide, which looks more like a manager or court-appointed receiver than an owner", ids)
        # Level 2: a court order the reviewer confirmed names a receiver or administrator for these buildings (research, after a pause)
        for item in orders:
            who = " and ".join(item.entities) if item.entities else "a receiver"
            if item.capacity == "receiver":
                add(a, b, 2, f"order:{who}", f"a court order, confirmed by the reviewer, names {who} as receiver or administrator for them", (item.id,))
            else:
                add(a, b, 2, f"record:{who}", f"a court record on an official site, confirmed by the reviewer, names {who} in connection with them", (item.id,))
        # Level 2: a party HPD named as respondent for both buildings (it may be an owner, a manager or a receiver)
        for name, lots in respondents.items():
            if a in lots and b in lots:
                add(a, b, 2, f"respondent:{name}", f"HPD named {name} as a respondent in housing litigation for both buildings",
                    _claim_ids(ledger, ("litigation",), name))
        # Level 2: one managing agent or site manager, or one agent office that is not a shared address
        for name, lots in managers.items():
            if a in lots and b in lots:
                scale = manager_scale.get(name)
                more = f", and for at least {_lots(scale)} citywide" if scale and scale > len(lots) else ""
                add(a, b, 2, f"manager:{name}", f"HPD lists {name} as managing agent or site manager{more}",
                    _claim_ids(ledger, ("hpd_role",), name))
        for addr, lots in hpd.agent_offices.items():
            if a in lots and b in lots and address_key(addr) not in hub_keys:
                add(a, b, 2, f"office:{addr}", "one managing agent office is registered for them", _claim_ids(ledger, ("agent_office",)))
        # Level 3: linked by deals
        gids = tuple(i.id for i in ledger.items if i.kind == "deed" and "tied together by their latest deeds" in i.claim)
        for n, g in enumerate(groups.groups):
            if a in g.lots and b in g.lots and len(g.lots) >= 2:
                add(a, b, 3, f"deedgroup:{n}", f"the latest deeds are linked: {_tie(g)}", gids)
        for c in acris:
            if len(c.borrowers) >= 2 and a in c.lots and b in c.lots:
                add(a, b, 3, f"financing:{c.borrowers[0]}", f"{' and '.join(c.borrowers[:3])} are named together on "
                    f"{len(c.documents)} mortgage or agreement {'document' if len(c.documents) == 1 else 'documents'}",
                    _claim_ids(ledger, ("acris_link",), c.borrowers[0]))
        if da and db:
            for m in resolved.merges:
                if m.source == SAME_DAY_SOURCE and {canon(x) for x in da.owners} & {canon(x) for x in m.names} \
                        and {canon(x) for x in db.owners} & {canon(x) for x in m.names} and da.owners != db.owners:
                    add(a, b, 3, f"sameday:{m.names[0]}", f"sibling companies {' and '.join(m.names)} appear on deeds recorded the same day",
                        _claim_ids(ledger, ("merge",), m.names[0]))
        for l in prov.links:
            if not l.has_edge or not between(l.nodes, a, b):
                continue
            if l.kind in ("deed", "curated"):
                add(a, b, 3, f"prov:{l.kind}:{l.nodes}", f"the build links their records through a {'shared deed' if l.kind == 'deed' else 'curated connection'}",
                    _claim_ids(ledger, ("graph_edge",), *l.names))
            elif l.kind == "company" and l.basis == "owner":
                add(a, b, 3, f"prov:company:{l.nodes}", "the build joins their records through a corporate owner that HPD lists on both",
                    _claim_ids(ledger, ("graph_edge",), *l.names))
        # Level 4: record matching
        for e in portfolio.edges:
            if between((e.source, e.target), a, b):
                add(a, b, 4, f"edge:{e.edge_type}:{min(e.source, e.target)}-{max(e.source, e.target)}",
                    f"the build joins their landlord records by {e.edge_type.replace('CONNECTED_BY_', '').lower()}")
        for node_id, lots in node_lots.items():
            if a in lots and b in lots:
                add(a, b, 4, f"node:{node_id}", "one landlord record covers them")
        for s in prov.splink:
            if a in s.lots and b in s.lots:
                add(a, b, 4, f"splink:{s.owner_id}", f"Splink treats their owner records as one person ({s.basis} match)")
    return links


def assess_cluster(
    core: tuple[str, ...], portfolio: Portfolio, shares: Shares, deeds: DeedFindings, hpd: HpdFindings, hubs: AddressFindings,
    acris: tuple[FinancingCluster, ...], prov: ProvenanceFindings, groups: DeedGroups, resolved: ResolvedEntities,
    footprints: dict[str, int], ledger: Ledger, manager_footprints: dict[str, int] | None = None, litigation=None, orders=(),
) -> LevelResult:
    links = build_links(core, portfolio, shares, deeds, hpd, hubs, acris, prov, groups, resolved, footprints, ledger,
                        manager_footprints, litigation, orders)
    level = level_of(core, links)
    for l in links:   # every item a link rests on records the level and the party it points to
        for item_id in l.ids:
            ledger.annotate(item_id, level=l.level, capacity="receiver" if l.key.startswith("order:") else CAPACITY[l.level])
    basis = relied_on(core, links)
    keys = {l.key for l in basis if l.level <= level}
    fragile = level < 5 and any(level_of(core, [l for l in basis if l.key != k]) > level for k in keys)
    used = sorted((l for l in basis if l.level <= level), key=lambda l: (l.level, l.key)) if level < 5 else []
    types = {b: (deeds.latest[b].owner_type if b in deeds.latest else "") for b in core}
    hdfc = tuple(b for b in core if types[b] in ("hdfc", "hdfc_plus_llc"))
    addr = {lot.bbl: lot.address for lot in portfolio.lots}
    names = ", ".join(addr.get(b, b) for b in core)
    if level == 5:
        detail = f"No link between the buildings ({names}) was found in the records checked. {UNCONFIRMED[5]}"
        ids: tuple[str, ...] = ()
    else:
        seen: dict[str, tuple[PairLink, set[str]]] = {}
        for l in used:
            first, cover = seen.setdefault(l.key, (l, set()))
            cover.update(l.pair)
        every = "both buildings" if len(core) == 2 else f"all {len(core)} buildings"
        # What holds the cluster together at this level first (links that reach every building), then the rest.
        ranked = sorted(seen.values(), key=lambda lc: (len(lc[1]) < len(core), lc[0].level != level, -len(lc[1]), lc[0].level, lc[0].key))
        clauses = [f"{l.text} ({every if len(cover) == len(core) else f'{len(cover)} of the {len(core)} buildings'})"
                   for l, cover in ranked[:4]]
        detail = (f"Level {level}: {LEVEL_LABELS[level].lower()}. For the buildings at {names}: " + "; ".join(clauses) + ". "
                  f"{UNCONFIRMED[level]}")
        ids = tuple(dict.fromkeys(i for l in used for i in l.ids))
    if hdfc:
        detail += f" {len(hdfc)} of the {len(core)} buildings {'is' if len(hdfc) == 1 else 'are'} held by an HDFC. {HDFC_NOTE}"
    people = {n: max(footprints.get(n, 0), len(hpd.principals.get(n, ()))) for n in {l.key.split(":", 1)[1] for l in links if l.key.startswith("person:")}}
    return LevelResult(
        core=core, level=level, label=LEVEL_LABELS[level], party=PARTY[level], detail=detail, links=tuple(links), hdfc=hdfc,
        fragile=fragile, reasons=ids, outside=tuple(b for b in core if b in {f.bbl for f in shares.outside}), reach=people,
    )


def level_timing(levels: LevelResult, ledger: Ledger) -> str:
    """One line on whether the evidence is current, and as of when. Empty when no item the level rests on says."""
    items = [ledger.get(i) for i in levels.reasons]
    statuses = {i.status for i in items if i.status}
    dates = [d for i in items for d in (i.as_of or i.source_date,) if d]
    parts = []
    if "historical" in statuses:
        parts.append("Some of this evidence is historical (an expired HPD registration)")
    elif statuses == {"current"}:
        parts.append("Current: the HPD registrations it rests on have not expired")
    if dates:
        parts.append(f"records as of {max(dates)}")
    return "; ".join(parts) + "." if parts else ""


def link_clauses(levels: LevelResult) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """One sentence per piece of evidence the level rests on, with the ledger items that back it (links with none are left out)."""
    if levels.level >= 5:
        return ()
    seen: dict[str, tuple[PairLink, set[str]]] = {}
    for l in sorted((l for l in relied_on(levels.core, levels.links) if l.level <= levels.level), key=lambda l: (l.level, l.key)):
        seen.setdefault(l.key, (l, set()))[1].update(l.pair)
    n = len(levels.core)
    every = "both buildings" if n == 2 else f"all {n} buildings"
    ranked = sorted(seen.values(), key=lambda lc: (len(lc[1]) < n, lc[0].level != levels.level, -len(lc[1]), lc[0].level, lc[0].key))
    out = []
    for l, cover in ranked:
        if l.ids:
            out.append((f"{l.text[0].upper()}{l.text[1:]} ({every if len(cover) == n else f'{len(cover)} of the {n} buildings'}).", l.ids))
    return tuple(out[:6])


def as_verdict(levels: LevelResult, district_lots: int, ledger: Ledger):
    """The level in the shape the report writer, verifier and renderer already take."""
    from watchline.pr.rubric import Verdict

    return Verdict(
        label=f"Level {levels.level}: {levels.label.lower()}" if levels.level < 5 else "Level 5: nothing found in the records checked",
        detail=levels.detail, district_lots=district_lots, margin=None, measures={}, flags={}, signals=(), reasons=levels.reasons,
        level=levels.level, core=levels.core, clauses=link_clauses(levels), party=levels.party, fragile=levels.fragile, timing=level_timing(levels, ledger),
    )
