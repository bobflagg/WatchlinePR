"""The rubric node: one verdict from the shares and signals, using only the numbers in specs/rubric-thresholds.md.

No database, no LLM. The verdict carries its plain-language detail (hedged, no individuals' home addresses), the
margin to the nearest threshold (for the pause check), the flags to list separately and the ledger ids it rests on.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from watchline.pr.collectors.acris_links import FinancingCluster
from watchline.pr.collectors.address_hubs import AddressFindings
from watchline.pr.collectors.compute_shares import Share, Shares
from watchline.pr.collectors.deed_groups import DeedGroups
from watchline.pr.collectors.provenance import ProvenanceFindings
from watchline.pr.collectors.resolve_entities import ResolvedEntities
from watchline.pr.collectors.scope_ad import Scope
from watchline.pr.ledger import Ledger
from watchline.pr.names import address_key, nice_case
from watchline.pr.owner_types import NETWORK_TYPES

ONE_OWNER_SHARE = 0.80          # one entity or one named person
HDFC_PREDOMINANT_SHARE = 0.80
NETWORK_SHARE = 0.50
OPERATION_OFFICE_SHARE = 0.80
SHARED_MANAGER_SHARE = 0.80     # "run from one office" for a network
MIN_LOTS_HDFC_VERDICT = 3
MIN_LOTS_FOR_ANY_OTHER = 3
SAME_DAY_SOURCE = "ACRIS deed documents recorded on the same day"

ONE_OWNER = "Appears to have one owner"
ONE_OPERATION = "Appears run as one operation; ownership unconfirmed"
ONE_HDFC = "Held by one HDFC"
MOSTLY_HDFC = "Predominantly held by one HDFC"
NETWORK = "A network of separate owners"
SEVERAL = "Several separate owner groups with shared management"
CANT_TELL = "Can't tell"
LABELS = {ONE_OWNER, ONE_OPERATION, ONE_HDFC, MOSTLY_HDFC, NETWORK, SEVERAL, CANT_TELL}
SHARED_PERSON_SHARE = 0.80      # one officer or agent across the district lots, for the 'several groups' verdict

HDFC_CAVEAT = ("These registrations show shared leadership and management; they do not establish personal ownership "
               "or unilateral control by an officer.")


@dataclass(frozen=True)
class Verdict:
    label: str
    detail: str
    district_lots: int
    margin: float | None                 # points between the deciding measure and its threshold; None if no measure applies
    measures: dict[str, float]           # name -> share of district lots (0 to 1)
    flags: dict[str, tuple[str, ...]]    # "llc" and "hdfc_plus_llc" lots, listed separately in the report
    signals: tuple[str, ...]             # independent signals found (for the operation verdict)
    reasons: tuple[str, ...]             # ledger ids the verdict rests on
    notes: tuple[str, ...] = field(default=())
    level: int | None = None             # 1 to 5 when the verdict is a level (see levels.py)
    party: str = ""                      # who the buildings share, for a level
    fragile: bool = False                # a level that rests on a single link
    core: tuple[str, ...] = ()           # the cluster's core buildings (BBLs), for a level
    clauses: tuple[tuple[str, tuple[str, ...]], ...] = ()   # (sentence, ledger ids) for each link the level rests on
    timing: str = ""                     # "current" or "historical" wording with as-of dates, for a level


def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def _lots(n: int) -> str:
    return f"{n} {'lot' if n == 1 else 'lots'}"


def _ids(ledger: Ledger, *needles: str, role: str | None = None) -> list[str]:
    """Share items whose claim or entities mention every needle."""
    out = []
    for i in ledger.items:
        if i.kind != "share" or (role and i.role != role):
            continue
        text = " ".join([i.claim, *i.entities]).upper()
        if all(n.upper() in text for n in needles):
            out.append(i.id)
    return out


def _record_ids(ledger: Ledger, name: str) -> list[str]:
    """HPD role and deed items that name an owner entity or person (the records behind a share)."""
    return [i.id for i in ledger.items if i.kind in ("hpd_role", "deed") and name.upper() in i.claim.upper()]


def _first(shares: tuple[Share, ...]) -> Share | None:
    return shares[0] if shares else None


def rubric(
    scope: Scope, shares: Shares, hubs: AddressFindings, acris: tuple[FinancingCluster, ...],
    prov: ProvenanceFindings, resolved: ResolvedEntities, ledger: Ledger, groups: DeedGroups | None = None,
) -> Verdict:
    n = shares.n
    ad = scope.ad
    if n == 0:
        return Verdict(CANT_TELL, f"None of this portfolio's lots was found in Assembly District {ad}.", 0, None, {}, {}, (), ())

    types = shares.owner_types
    district = set(shares.district_lots)
    entity = _first(shares.entities)
    person = _first(shares.principals)
    office = _first(shares.agent_offices)
    agent = _first(shares.agents)
    flags = {k: tuple(f.bbl for f in v) for k, v in shares.flags.items()}
    measures = {
        "top_entity": entity.share if entity else 0.0, "top_person": person.share if person else 0.0,
        "top_agent_office": office.share if office else 0.0, "network": shares.network_share,
    }

    def network_on(lots) -> bool:
        return any(b in types.get(t, ()) for t in NETWORK_TYPES for b in lots)

    def verdict(label, detail, margin, reasons, signals=(), notes=()):
        return Verdict(label, detail, n, None if margin is None else round(margin, 1), measures, flags, tuple(signals), tuple(dict.fromkeys(reasons)), tuple(notes))

    # 1. A clean single owner: one entity or one named person covers the district, with no HDFC, nonprofit or public lots.
    # A lot whose latest deed owner is outside the landlord group is not covered, whatever HPD lists.
    outside = {f.bbl for f in shares.outside}
    for kind, top in (("person", person), ("entity", entity)):
        if top is None:
            continue
        covered = sum(1 for b in top.lots if b not in outside)
        cover = covered / n
        needed = covered == n if n < MIN_LOTS_FOR_ANY_OTHER else cover >= ONE_OWNER_SHARE
        if needed and not network_on(top.lots):
            if kind == "person":
                companies = len({e.name for e in shares.entities if set(e.lots) & set(top.lots)})
                through = f", through {companies} separate companies" if companies > 1 else ""
                detail = (f"{top.name} is listed as head officer or individual owner for {top.count} of the {n} lots in "
                          f"Assembly District {ad} ({_pct(top.share)}){through}.")
            else:
                detail = (f"{top.name} is the owner on record for {top.count} of the {n} lots in Assembly District {ad} "
                          f"({_pct(top.share)}).")
            if covered < top.count:
                detail += (f" {_lots(top.count - covered)} of these {'has' if top.count - covered == 1 else 'have'} a latest deed owner "
                           "outside the group and are not counted.")
            return verdict(ONE_OWNER, detail, (cover - ONE_OWNER_SHARE) * 100 if n >= 3 else None,
                           _ids(ledger, top.name) + _record_ids(ledger, top.name) + _ids(ledger, role="owner_type"))

    # 2. Small districts: nothing else can be asserted.
    if n < MIN_LOTS_FOR_ANY_OTHER:
        return verdict(CANT_TELL, f"Only {_lots(n)} of this portfolio {'is' if n == 1 else 'are'} in Assembly District {ad}, "
                       "too few to judge how the portfolio holds together there.", None, _ids(ledger, role="owner_type"))

    # 3. Held by one HDFC / predominantly held by one HDFC (the HDFC is confirmed by the latest deed on each lot).
    hdfc = next((e for e in shares.entities if shares.entity_types.get(e.name) == "hdfc"), None)
    if hdfc is not None:
        confirmed = [b for b in hdfc.lots if b in types.get("hdfc", ())]
        link_text = _hdfc_links(shares, person, agent, n)
        if len(confirmed) == n:
            return verdict(ONE_HDFC, f"{hdfc.name} holds all {n} lots in Assembly District {ad}. {link_text}{HDFC_CAVEAT}",
                           (hdfc.share - HDFC_PREDOMINANT_SHARE) * 100, _hdfc_ids(ledger, hdfc, person, agent))
        if len(confirmed) * 5 >= n * 4:
            others = [e for e in shares.entities if e.name != hdfc.name]
            rest = "; ".join(f"{e.name} ({e.count})" for e in others) or "other owners"
            count_text = (f"{hdfc.name} holds {len(confirmed)} of the {n} lots in Assembly District {ad} "
                          f"({_pct(len(confirmed) / n)}). The other {n - len(confirmed)} are held by {rest}.")
            return verdict(MOSTLY_HDFC, f"{count_text} {link_text}{HDFC_CAVEAT}",
                           (len(confirmed) / n - HDFC_PREDOMINANT_SHARE) * 100, _hdfc_ids(ledger, hdfc, person, agent))

    # 4. A network of separate owners.
    if shares.network_share >= NETWORK_SHARE:
        owners = len(shares.entities)
        text = (f"HDFC, nonprofit or public owners hold {_pct(shares.network_share)} of the {n} lots in Assembly District "
                f"{ad}, spread over {owners} owner entities; the largest, {entity.name}, holds {entity.count}.")
        if agent is not None and agent.share >= SHARED_MANAGER_SHARE:
            text += f" {agent.name} is the registered agent on {agent.count} of them, so the network appears to be run from one office."
        names = {"llc": "LLC", "hdfc_plus_llc": "HDFC-plus-LLC"}
        other = [f"{len(v)} {names[k]} {'lot' if len(v) == 1 else 'lots'}" for k, v in flags.items()]
        if other:
            text += " Listed separately, because their owners are not HDFCs alone: " + " and ".join(other) + "."
        return verdict(NETWORK, text, (shares.network_share - NETWORK_SHARE) * 100,
                       _ids(ledger, role="owner_type") + _ids(ledger, entity.name) + (_ids(ledger, agent.name) if agent else []))

    # 5. Run as one operation, ownership unconfirmed: one managing agent office plus an independent signal.
    notes: list[str] = []
    signals, signal_ids = _signals(scope, acris, prov, resolved, ledger)
    hub_keys = {address_key(h) for h in hubs.hubs}
    if office is not None and office.share >= OPERATION_OFFICE_SHARE:
        if address_key(office.name) in hub_keys:
            notes.append(f"The shared office, {nice_case(office.name)}, is an address used by many different landlords, so it does not count.")
        elif signals:
            how_many = f"All {n}" if office.count == n else f"{office.count} of the {n}"
            detail = (f"{how_many} lots in Assembly District {ad} ({_pct(office.share)}) share one managing agent "
                      f"office, and {signals[0]}. No single owner is established.")
            return verdict(ONE_OPERATION, detail, (office.share - OPERATION_OFFICE_SHARE) * 100,
                           _ids(ledger, office.name.split()[0], role="operation") + signal_ids, signals, notes)
        else:
            notes.append("One agent office serves most lots, but no second independent signal was found.")

    # 6. Several owner groups: the deeds split the district lots into separate groups, but one officer or agent covers them.
    if groups is not None and len(groups.groups) >= 2 and groups.groups[0].lots.__len__() / n < ONE_OWNER_SHARE:
        link = next((s for s in (person, agent) if s is not None and s.share >= SHARED_PERSON_SHARE), None)
        if link is not None:
            return verdict(SEVERAL, _several_detail(ad, n, groups, person, agent, link), None,
                           _ids(ledger, link.name) + _record_ids(ledger, link.name) + _group_ids(ledger) + _ids(ledger, "outside this landlord group"),
                           notes=notes)

    # 7. Everything else.
    near = {k: v for k, v in (("top_entity", ONE_OWNER_SHARE), ("top_person", ONE_OWNER_SHARE),
                              ("top_agent_office", OPERATION_OFFICE_SHARE), ("network", NETWORK_SHARE)) if measures[k] < v}
    margin = min(((v - measures[k]) * 100 for k, v in near.items()), default=None)
    detail = (f"No single owner covers {_pct(ONE_OWNER_SHARE)} of the {n} lots in Assembly District {ad}, and the "
              f"other tests were not met. The largest owner entity holds {entity.count}.")
    return verdict(CANT_TELL, detail, margin, _ids(ledger, role="owner_type"), signals, notes)


def _group_ids(ledger: Ledger) -> list[str]:
    return [i.id for i in ledger.items if i.kind == "deed" and "tied together by their latest deeds" in i.claim]


def _tie(g) -> str:
    filed = any("submission" in r for r in g.reasons)
    sellers = any("seller" in r for r in g.reasons)
    if filed and sellers:
        return "deeds filed together, with shared sellers"
    if filed:
        return "deeds filed together"
    if sellers:
        return "shared sellers"
    return "the same deed owner"


def _group_text(g, owners_shown: int = 2) -> str:
    names = [nice_case(o) for o in g.owners[:owners_shown]]
    more = len(g.owners) - owners_shown
    who = " and ".join(names) if len(names) <= 2 and more <= 0 else ", ".join(names) + f" and {more} other owner companies"
    if len(g.lots) == 1:
        return f"1 lot held by {who}"
    return f"{_lots(len(g.lots))} held through {who} ({_tie(g)})"


def _several_detail(ad, n, groups: DeedGroups, person, agent, link) -> str:
    shown = groups.groups[:4]
    parts = "; ".join(_group_text(g) for g in shown)
    rest = n - sum(len(g.lots) for g in shown)
    if rest > 0:
        parts += f"; and {_lots(rest)} in smaller groups"
    text = (f"The {n} lots in Assembly District {ad} fall into {len(groups.groups)} groups by their latest deeds: {parts}. "
            f"{link.name} is listed as {'head officer or individual owner' if link is person else 'registered agent'} on {link.count} of the {n} lots. ")
    return text + ("A shared officer or manager does not show common ownership: the same person can act for several different owners, "
                   "for example as a manager.")


def _hdfc_links(shares: Shares, person: Share | None, agent: Share | None, n: int) -> str:
    parts = []
    if person is not None and person.share >= 0.5:
        parts.append(f"{person.name} is listed as head officer or individual owner on {person.count} of the {n} district lots")
    if agent is not None and agent.share >= 0.5:
        parts.append(f"{agent.name} is the registered agent on {agent.count}")
    return ("; ".join(parts) + ". ") if parts else ""


def _hdfc_ids(ledger: Ledger, hdfc: Share, person: Share | None, agent: Share | None) -> list[str]:
    return _ids(ledger, hdfc.name) + (_ids(ledger, person.name) if person else []) + (_ids(ledger, agent.name) if agent else []) \
        + _ids(ledger, role="owner_type")


def _signals(scope, acris, prov, resolved, ledger) -> tuple[list[str], list[str]]:
    """Independent signals for the operation verdict: a shared mortgage, same-day sibling deeds, a verified deed link, a checked company link."""
    district = set(scope.in_ad)
    signals: list[str] = []
    ids: list[str] = []
    shared = sorted((c for c in acris if len(c.borrowers) >= 2 and district & set(c.lots)),
                    key=lambda c: (-len(c.documents), c.borrowers))
    if shared:
        c = shared[0]
        docs = f"{len(c.documents)} mortgage or agreement {'document' if len(c.documents) == 1 else 'documents'}"
        signals.append(f"{' and '.join(c.borrowers[:3])} are named together as borrowers on {docs}")
        ids += [i.id for i in ledger.items if i.kind == "acris_link" and set(c.borrowers[:1]) & set(i.entities)]
    same_day = [m for m in resolved.merges if m.source == SAME_DAY_SOURCE]
    if same_day:
        signals.append(f"sibling companies {' and '.join(same_day[0].names)} appear on deeds recorded the same day")
        ids += [i.id for i in ledger.items if i.kind == "merge" and set(same_day[0].names) <= set(i.entities)]
    linked = [l for l in prov.links if l.kind == "deed" and l.has_edge and l.in_ad]
    if linked:
        signals.append(f"the build links {linked[0].names[0]} and {linked[0].names[1]} through a shared deed")
        ids += [i.id for i in ledger.items if i.kind == "graph_edge" and set(linked[0].names) <= set(i.entities)]
    owner_linked = [l for l in prov.links if l.kind == "company" and l.basis == "owner" and l.has_edge and l.in_ad]
    if owner_linked:
        signals.append(f"the build joins {owner_linked[0].names[0]} and {owner_linked[0].names[1]} through a corporate owner "
                       "that HPD lists on both records' buildings")
        ids += [i.id for i in ledger.items if i.kind == "graph_edge" and set(owner_linked[0].names) <= set(i.entities)]
    return signals, ids
