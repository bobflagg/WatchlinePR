"""Collector: HPD registration roles for each lot (Postgres, read-only).

Owner-side roles (head officer, officer, individual or joint owner) show who stands behind the owner companies.
Manager-side roles (agent, site manager) show who runs the buildings. Names are exact-normalized only; fuzzy merges
belong to resolve_entities. One ledger item per person or office, listing every lot it covers.
Business addresses are kept only for agents' offices.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from dataclasses import dataclass, field
from typing import Any, Callable

from watchline.pr import queries
from watchline.pr.collectors.load_portfolio import Portfolio
from watchline.pr.collectors.scope_ad import Scope
from watchline.pr.ledger import Ledger
from watchline.pr.names import contact_name, normalize_name, office_address

RunSql = Callable[[queries.Query, dict[str, Any]], list[dict[str, Any]]]
OWNER_SIDE = {"HeadOfficer", "Officer", "IndividualOwner", "JointOwner"}
MANAGER_SIDE = {"Agent", "SiteManager"}
SOURCE_LIST_LIMIT = 5


@dataclass(frozen=True)
class HpdFindings:
    owner_companies: dict[str, tuple[str, ...]]        # bbl -> corporate owner names
    owner_side: dict[str, frozenset[str]]              # person -> bbls
    manager_side: dict[str, frozenset[str]]            # person or company -> bbls
    agent_offices: dict[str, frozenset[str]]           # office address -> bbls
    unregistered: tuple[str, ...]                      # bbls with no HPD registration contacts
    # Used by resolve_entities (name -> data from the HPD contact rows; owner companies and owner-side people only):
    addresses: dict[str, frozenset[str]]               # name -> business addresses (office_address form)
    registrations: dict[str, tuple[str, ...]]          # name -> registration ids
    officers_of: dict[str, frozenset[str]]             # owner company -> owner-side people on the same registration
    principals: dict[str, frozenset[str]]              # head officers and individual owners -> bbls (the rubric's named person)
    agents: dict[str, frozenset[str]]                  # agent (person or company) -> bbls, Agent role only
    manager_addresses: dict[str, frozenset[str]] = field(default_factory=dict)   # agent or site manager name -> business addresses


def _source(registration_ids: list[str]) -> str:
    ids = sorted(set(registration_ids))
    more = f" (and {len(ids) - SOURCE_LIST_LIMIT} more)" if len(ids) > SOURCE_LIST_LIMIT else ""
    return f"HPD registrations: {', '.join(ids[:SOURCE_LIST_LIMIT])}{more}"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _status(ends_by_bbl: dict[str, list[str]], bbls: list[str], today: str) -> str | None:
    """current when every lot has a registration that has not expired; historical otherwise; None without end dates."""
    if not ends_by_bbl:
        return None
    return "current" if all(any(e >= today for e in ends_by_bbl.get(b, ())) for b in bbls) else "historical"


def collect_hpd_roles(run_sql: RunSql, portfolio: Portfolio, scope: Scope, ledger: Ledger,
                      today: str | None = None) -> HpdFindings:
    today = today or date.today().isoformat()
    bbls = [lot.bbl for lot in portfolio.lots]
    rows = run_sql(queries.LOT_HPD_CONTACTS, {"bbls": bbls})
    in_ad = set(scope.in_ad)

    owners: dict[str, set[str]] = defaultdict(set)
    people: dict[tuple[str, str], dict[str, Any]] = {}      # (side, name) -> {bbls, roles, regs, dates, companies}
    offices: dict[str, dict[str, Any]] = {}
    registered: set[str] = set()
    addresses: dict[str, set[str]] = defaultdict(set)
    manager_addresses: dict[str, set[str]] = defaultdict(set)
    registrations: dict[str, set[str]] = defaultdict(set)
    reg_companies: dict[tuple[str, str], set[str]] = defaultdict(set)   # (bbl, registration) -> owner companies
    reg_people: dict[tuple[str, str], set[str]] = defaultdict(set)      # (bbl, registration) -> owner-side people

    for row in rows:
        bbl, kind = row["bbl"], row["type"]
        registered.add(bbl)
        name = contact_name(row)
        if not name:
            continue
        reg_key = (bbl, str(row["registrationid"]))
        if kind == "CorporateOwner" or kind in OWNER_SIDE:
            registrations[name].add(str(row["registrationid"]))
            if office_address(row):
                addresses[name].add(office_address(row))
        if kind in MANAGER_SIDE and office_address(row):
            manager_addresses[name].add(office_address(row))
        if kind == "CorporateOwner":
            owners[bbl].add(name)
            reg_companies[reg_key].add(name)
            continue
        if kind in OWNER_SIDE:
            reg_people[reg_key].add(name)
        side = "owner" if kind in OWNER_SIDE else "manager" if kind in MANAGER_SIDE else None
        if side is None:
            continue
        rec = people.setdefault((side, name), {"bbls": set(), "roles": set(), "regs": [], "dates": [], "companies": set(),
                                                    "ends": defaultdict(list)})
        rec["bbls"].add(bbl)
        rec["roles"].add(kind)
        rec.setdefault("by_role", defaultdict(set))[kind].add(bbl)
        rec["regs"].append(str(row["registrationid"]))
        if row.get("lastregistrationdate"):
            rec["dates"].append(str(row["lastregistrationdate"])[:10])
        if row.get("registrationenddate"):
            rec["ends"][bbl].append(str(row["registrationenddate"])[:10])
        if kind == "Agent":
            addr = office_address(row)
            if addr:
                off = offices.setdefault(addr, {"bbls": set(), "names": set(), "regs": [], "dates": [], "ends": defaultdict(list)})
                off["bbls"].add(bbl)
                off["names"].add(name)
                off["regs"].append(str(row["registrationid"]))
                if row.get("lastregistrationdate"):
                    off["dates"].append(str(row["lastregistrationdate"])[:10])
                if row.get("registrationenddate"):
                    off["ends"][bbl].append(str(row["registrationenddate"])[:10])

    for (side, name), rec in people.items():
        if side == "owner":
            rec["companies"] = {c for b in rec["bbls"] for c in owners.get(b, ())}

    role_word = {"HeadOfficer": "head officer", "Officer": "officer", "IndividualOwner": "individual owner",
                 "JointOwner": "joint owner", "Agent": "agent", "SiteManager": "site manager"}

    for (side, name), rec in sorted(people.items(), key=lambda kv: (-len(kv[1]["bbls"]), kv[0])):
        lots = sorted(rec["bbls"])
        roles = ", ".join(role_word[r] for r in sorted(rec["roles"]))
        if side == "owner":
            n_co = len(rec["companies"])
            claim = (f"HPD lists {name} as {roles} for {_plural(n_co, 'owner company', 'owner companies')} "
                     f"covering {_plural(len(lots), 'lot', 'lots')}.")
            role, tier = "ownership", "strong" if len(lots) >= 2 else "none"
            entities = [name, *sorted(rec["companies"])[:8]]
        else:
            claim = f"HPD lists {name} as {roles} for {_plural(len(lots), 'lot', 'lots')}."
            role, tier = "operation", "medium" if len(lots) >= 2 else "none"
            entities = [name]
        ledger.add(
            kind="hpd_role", claim=claim, role=role, tier=tier, source=_source(rec["regs"]),
            query_id=queries.LOT_HPD_CONTACTS.id, lots=lots, in_ad=[b for b in lots if b in in_ad],
            entities=entities, source_date=max(rec["dates"]) if rec["dates"] else None,
            as_of=max(rec["dates"]) if rec["dates"] else None, status=_status(rec["ends"], lots, today),
        )

    for addr, off in sorted(offices.items(), key=lambda kv: (-len(kv[1]["bbls"]), kv[0])):
        lots = sorted(off["bbls"])
        ledger.add(
            kind="agent_office",
            claim=f"HPD lists agents at {addr} for {_plural(len(lots), 'lot', 'lots')} (agents: {', '.join(sorted(off['names'])[:6])}).",
            role="operation", tier="medium" if len(lots) >= 2 else "none", source=_source(off["regs"]),
            query_id=queries.LOT_HPD_CONTACTS.id, lots=lots, in_ad=[b for b in lots if b in in_ad],
            entities=sorted(off["names"])[:6], source_date=max(off["dates"]) if off["dates"] else None,
            as_of=max(off["dates"]) if off["dates"] else None, status=_status(off["ends"], lots, today),
        )

    unregistered = tuple(b for b in bbls if b not in registered)
    if unregistered:
        ledger.add(
            kind="check",
            claim=f"No HPD registration contacts found for {_plural(len(unregistered), 'lot', 'lots')}.",
            role="context", tier="none", source="HPD registrations", query_id=queries.LOT_HPD_CONTACTS.id,
            lots=unregistered, in_ad=[b for b in unregistered if b in in_ad], outcome="none_found",
        )

    return HpdFindings(
        owner_companies={b: tuple(sorted(v)) for b, v in owners.items()},
        owner_side={n: frozenset(r["bbls"]) for (s, n), r in people.items() if s == "owner"},
        manager_side={n: frozenset(r["bbls"]) for (s, n), r in people.items() if s == "manager"},
        agent_offices={a: frozenset(o["bbls"]) for a, o in offices.items()},
        unregistered=unregistered,
        principals={n: frozenset(b for r in ("HeadOfficer", "IndividualOwner") for b in rec["by_role"].get(r, ()))
                    for (s, n), rec in people.items() if s == "owner" and rec["roles"] & {"HeadOfficer", "IndividualOwner"}},
        agents={n: frozenset(rec["by_role"]["Agent"]) for (s, n), rec in people.items()
                if s == "manager" and "Agent" in rec["roles"]},
        addresses={n: frozenset(a) for n, a in addresses.items()},
        manager_addresses={n: frozenset(a) for n, a in manager_addresses.items()},
        registrations={n: tuple(sorted(r)) for n, r in registrations.items()},
        officers_of={
            c: frozenset(p for k, companies in reg_companies.items() if c in companies for p in reg_people.get(k, ()))
            for c in {c for cs in reg_companies.values() for c in cs}
        },
    )
