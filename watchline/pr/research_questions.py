"""The research questions (specs/research-agent.md), built from a finished cluster analysis by code, not by a model.

Ranked: (1) operators on links, (1b) the agents at a shared office, (2) receivers and administrators, (3) aliases, (4) who stands behind an owner company,
(5) leads Bob supplied, to be verified. A question names people and companies already in the report and the cluster's
building addresses (buildings) and nothing else in the text. The entities' HPD business addresses ride along in `addresses` for the agent's searches only (Bob, 2026-12-28).
"""

from __future__ import annotations

from dataclasses import dataclass

from watchline.pr.ledger import Ledger
from watchline.pr.names import normalize_name
from watchline.pr.owner_types import NETWORK_TYPES

OPERATOR, RECEIVER, ALIAS, BEHIND, VERIFY = "operator", "receiver", "alias", "behind", "verify"
MAX_QUESTIONS = 12


@dataclass(frozen=True)
class Question:
    id: str
    kind: str
    text: str
    entities: tuple[str, ...]
    buildings: tuple[str, ...]            # street addresses of the core buildings the question is about
    basis: tuple[str, ...] = ()           # ledger ids the question comes from
    searches: int = 3                     # this question's own caps
    fetches: int = 5
    capacity: str | None = None           # what a supported claim would say the party is
    owners: tuple[str, ...] = ()          # latest-deed owner names of the core buildings: search terms for the agent
    addresses: tuple[str, ...] = ()       # HPD business addresses of the entities: the agent may use them to tell people apart in a search;
                                          # they stay out of claims, the ledger, the report and the saved files (see claims.validate_claims)


def _shown(addresses: list[str]) -> str:
    return ", ".join(addresses[:-1]) + f" and {addresses[-1]}" if len(addresses) > 1 else addresses[0] if addresses else "these buildings"


def core_names(a) -> set[str]:
    """Canonical names of the people and companies tied to the core buildings."""
    core, canon = set(a.levels.core), a.resolved.canonical
    names: set[str] = set()
    for table in (a.hpd.principals, a.hpd.manager_side, a.hpd.owner_side):
        names |= {canon.get(n, n) for n, lots in table.items() if set(lots) & core}
    for bbl in core:
        names |= {canon.get(n, n) for n in a.hpd.owner_companies.get(bbl, ())}
        if bbl in a.deeds.latest:
            names |= {canon.get(n, n) for n in a.deeds.latest[bbl].owners}
    return names


def entity_addresses(a, entities: tuple[str, ...]) -> tuple[str, ...]:
    """HPD business addresses (office form) registered for these entities, any spelling variant, for the agent's searches only."""
    canon = a.resolved.canonical
    wanted = {canon.get(e, e) for e in entities}
    found: list[str] = []
    for table in (a.hpd.addresses, a.hpd.manager_addresses):
        for name, addrs in table.items():
            if canon.get(name, name) in wanted:
                found += sorted(addrs)
    return tuple(dict.fromkeys(found))


def build_questions(a, leads: tuple[dict, ...] = ()) -> list[Question]:
    """Questions for a cluster analysis `a` (levels must be set). Returns at most MAX_QUESTIONS, strongest first."""
    if a.levels is None:
        return []
    core, canon = a.levels.core, a.resolved.canonical
    address = {lot.bbl: lot.address for lot in a.portfolio.lots}
    where = [address.get(b, b) for b in core]
    out: list[Question] = []
    seen: set[str] = set()
    deed_owners = tuple(sorted({canon.get(n, n) for b in core if b in a.deeds.latest for n in a.deeds.latest[b].owners}))[:4]

    def add(kind, text, entities, basis=(), searches=3, fetches=5, capacity=None, buildings=None, office=None):
        key = f"{kind}:{'|'.join(sorted(entities))}"
        if key in seen:
            return
        seen.add(key)
        out.append(Question(f"R{len(out) + 1}", kind, text, tuple(entities), tuple(buildings or where), tuple(basis), searches, fetches, capacity,
                            deed_owners, tuple(dict.fromkeys(entity_addresses(a, tuple(entities)) + ((office,) if office else ())))))

    # 1. Operators: people over the reach limit first (largest footprint first), then managing agents.
    # A cluster held at level 1 (one recorded owner) has no operator to ask about.
    ask = a.levels.level >= 2
    people = sorted({l.key.split(":", 1)[1] for l in a.levels.links if ask and l.key.startswith("person:") and l.level >= 2},
                    key=lambda n: (-a.levels.reach.get(n, 0), n))
    managers = sorted({l.key.split(":", 1)[1] for l in a.levels.links if ask and l.key.startswith("manager:")})
    for name in people + managers:
        ids = tuple(dict.fromkeys(i for l in a.levels.links if l.key.endswith(f":{name}") for i in l.ids))
        add(OPERATOR, f"Is {name} an owner, a manager or a court-appointed receiver for {_shown(where)}?", (name,), ids, capacity="operator")

    # 1b. A shared agent office: who operates the office HPD lists for these buildings (the agents and site managers registered there).
    #     The office address rides along in `addresses`; the question text stays free of it.
    asked = set(people) | set(managers)
    for l in a.levels.links:
        if not (ask and l.key.startswith("office:")):
            continue
        office = l.key.split(":", 1)[1]
        agents = sorted({canon.get(n, n) for n, lots in a.hpd.manager_side.items()
                         if set(lots) & set(core) and office in a.hpd.manager_addresses.get(n, ())} - asked)
        if agents:
            add(OPERATOR, f"Who operates the managing agent office that HPD lists for {_shown(where)}? HPD registers {_shown(agents)} there.",
                tuple(agents), l.ids, capacity="operator", office=office)

    # 2. Receivers and administrators: buildings with a 7A case first; one question for the cluster when there is an operator to ask about.
    sevens = [i for i in a.ledger.items if i.kind == "litigation" and i.capacity == "receiver"]
    seven_lots = [b for b in core if any(b in i.lots for i in sevens)]
    if seven_lots or people or managers:
        first = seven_lots + [b for b in core if b not in seven_lots]
        add(RECEIVER, f"Is a court-appointed receiver or administrator named for {_shown([address.get(b, b) for b in first])}?", (),
            tuple(i.id for i in sevens), capacity="receiver")

    # 3. Aliases: proposed merges among the names tied to the core buildings.
    names = core_names(a)
    for p in a.resolved.proposals:
        if names & {canon.get(n, n) for n in p.names}:
            joined = " and ".join(p.names)
            add(ALIAS, f"Are {joined} the same {p.kind}?", tuple(p.names), searches=2, fetches=3)

    # 4. Who stands behind an owner company: a company on a core deed with no officer or individual owner in HPD.
    for bbl in core:
        deed = a.deeds.latest.get(bbl)
        if not deed or deed.owner_type in NETWORK_TYPES or deed.owner_type == "hdfc_plus_llc":
            continue
        for company in sorted({canon.get(n, n) for n in deed.owners}):
            if not a.hpd.officers_of.get(company) and not a.hpd.principals.get(company) and normalize_name(company):
                add(BEHIND, f"Who stands behind {company}, the owner company of {address.get(bbl, bbl)}?", (company,),
                    searches=2, fetches=3, buildings=[address.get(bbl, bbl)])

    # 4b. Who stands behind an owner company that HPD does show officers for (the officers are named in the report already). At most 3.
    shown = set(people)
    for company in sorted({canon.get(n, n) for b in core for n in a.hpd.owner_companies.get(b, ())}):
        officers = sorted({canon.get(o, o) for o in a.hpd.officers_of.get(company, ())} - shown)
        if officers and sum(q.kind == BEHIND for q in out) < 6 and sum(q.kind == BEHIND and " as its officer" in q.text for q in out) < 3:
            add(BEHIND, f"Who stands behind {company}, an owner company for {_shown(where)}? HPD lists {_shown(officers)} as its {'officer' if len(officers) == 1 else 'officers'}.",
                (company, *officers), searches=2, fetches=3)

    # 5. Leads Bob supplied: look for a primary source that says the same thing.
    for lead in leads:
        who = canon.get(normalize_name(lead["entity"]), normalize_name(lead["entity"]))
        claim = lead["claim"].strip().rstrip(".")
        ids = tuple(i.id for i in a.ledger.items if i.kind == "lead" and who in i.entities and claim.lower() in i.claim.lower())
        add(VERIFY, f"Is it true that {who}: {claim}? Look for a court order or an official record.", (who,), ids, capacity="receiver" if "receiver" in claim.lower() else None)
    return out[:MAX_QUESTIONS]
