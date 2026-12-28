"""Collector: why the build's deed and curated edges exist (Watchline database, read-only).

A graph edge gives a type and a weight but not the reason. Two provenance tables say which deed document or curated
entry put two landlord nodes together. A shared deed shows joint dealing (a joint purchase or sale), not common
ownership: medium evidence of operation. A curated entry is a person-made connection from the project's list: also
medium, and a lead. There is no provenance table for company or Splink edges, so they are counted as "unexplained"
and the report must not lean on them. Lots come from the landlord nodes' own lots.

Company edges: watchline_company_nodes lists the corporations that nlr's shared-company pass merged owners through. The
pass does not tell an owner corporation from a managing agent, and its known errors are different people with the same
name joined through a management company. So each shared corporation is checked against the HPD registrations of the
two records' own lots: a corporate owner on both sides is medium evidence of one operator ("owner"); a managing agent
or site manager on both sides ("agent"), or an owner on one side and an agent on the other ("mixed"), is shared
management only; a corporation HPD does not show on either record's lots is "unverified". Merges that chain through a third owner share no corporation, and stay unexplained. Splink edges have
no provenance table, so they stay unexplained too.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from itertools import combinations
from typing import Any, Callable

from watchline.pr import queries
from watchline.pr.collectors.hpd_roles import HpdFindings
from watchline.pr.collectors.load_portfolio import Portfolio
from watchline.pr.collectors.scope_ad import Scope
from watchline.pr.ledger import Ledger
from watchline.pr.names import address_key, normalize_name

RunSql = Callable[[queries.Query, dict[str, Any]], list[dict[str, Any]]]
MAX_ITEMS = 15
DOCS_SHOWN = 3
SOURCE_DEEDS = "Watchline build tables: watchline_deed_nodes (deed documents shared by landlord records)"
SOURCE_CURATED = "Watchline build tables: watchline_curated_nodes (curated connection list)"
SOURCE_COMPANY = "Watchline build tables: watchline_company_nodes (corporations that joined owners), checked against HPD registrations"
SOURCE_SPLINK = "Watchline build tables: watchline_splink_nodes (HPD owner records that Splink treated as one person)"
OWNER_ROLES = {"CorporateOwner", "JointOwner", "IndividualOwner"}
MANAGER_ROLES = {"Agent", "SiteManager"}
SAME_BUILD = timedelta(hours=1)      # provenance tables written by one build carry stamps this close together


@dataclass(frozen=True)
class ProvenanceLink:
    kind: str                    # "deed", "curated" or "company"
    names: tuple[str, str]       # the two landlord records
    nodes: tuple[int, int]
    references: tuple[str, ...]  # deed document ids, or the curated entry label
    lots: tuple[str, ...]
    in_ad: tuple[str, ...]
    has_edge: bool               # the graph holds an edge of this type between the two nodes
    basis: str = ""              # company links only: "owner", "mixed", "agent" or "unverified" (see the module note)


@dataclass(frozen=True)
class SplinkGroup:
    owner_id: str
    nodes: tuple[int, ...]
    names: tuple[str, ...]        # distinct record names, as listed
    basis: str                    # "confirmed": the records of every node join up by same name and business address; "partial"; "name_only"
    joined: int                   # nodes in the largest group of nodes whose records share name and business address
    unmatched: int                # records in the owner that match no node (a chain may run through them)
    lots: tuple[str, ...]
    in_ad: tuple[str, ...]
    sources: tuple[str, ...]      # HPD contacts, bbl:registrationid:contactid


@dataclass(frozen=True)
class ProvenanceFindings:
    links: tuple[ProvenanceLink, ...]
    unchecked: tuple[tuple[int, int, str], ...]   # deed or curation edges with no provenance row
    unexplained: dict[str, int]                   # company edges with no shared corporation (chained) and Splink edges with no record rows
    splink: tuple[SplinkGroup, ...] = ()
    builds_differ: bool = False                   # the provenance tables carry build stamps more than an hour apart


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _pairs(groups: dict[str, set[int]]) -> dict[tuple[int, int], list[str]]:
    out: dict[tuple[int, int], list[str]] = defaultdict(list)
    for ref, nodes in groups.items():
        for a, b in combinations(sorted(nodes), 2):
            out[(a, b)].append(ref)
    return out


def _basis(corporation: str, bbls_a, bbls_b, hpd: HpdFindings | None) -> str:
    """How HPD shows the shared corporation on the two records' lots."""
    if hpd is None:
        return "unverified"
    key = normalize_name(corporation)
    owner = lambda bbls: any(normalize_name(c) == key for b in bbls for c in hpd.owner_companies.get(b, ()))  # noqa: E731
    manager = lambda bbls: any(normalize_name(n) == key and set(v) & set(bbls) for n, v in hpd.manager_side.items())  # noqa: E731
    if owner(bbls_a) and owner(bbls_b):
        return "owner"
    if (owner(bbls_a) or manager(bbls_a)) and (owner(bbls_b) or manager(bbls_b)):
        return "mixed" if owner(bbls_a) or owner(bbls_b) else "agent"
    return "unverified"


def _basis_from_roles(roles_a, roles_b) -> str:
    """How HPD roles stored with the build show the shared corporation on the two nodes."""
    a, b = set(roles_a), set(roles_b)
    if a & OWNER_ROLES and b & OWNER_ROLES:
        return "owner"
    if a & (OWNER_ROLES | MANAGER_ROLES) and b & (OWNER_ROLES | MANAGER_ROLES):
        return "mixed" if (a | b) & OWNER_ROLES else "agent"
    return "unverified"


def _stamp(value) -> datetime | None:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def same_person_name(a: str, b: str) -> bool:
    """Two personal names Splink may have matched: the same last name (a one-letter typo is tolerated) and first names that
    are equal, one a prefix of the other (DOUG and DOUGLAS), or very alike. Middle names are ignored."""
    ta, tb = normalize_name(a).split(), normalize_name(b).split()
    if not ta or not tb:
        return False
    if len(ta) == 1 or len(tb) == 1:
        return ta == tb
    last = SequenceMatcher(None, ta[-1], tb[-1]).ratio() >= 0.88
    fa, fb = ta[0], tb[0]
    first = fa == fb or fa.startswith(fb) or fb.startswith(fa) or SequenceMatcher(None, fa, fb).ratio() >= 0.8
    return last and first


def _splink_groups(rows: list[dict[str, Any]], nodes, district: set[str]) -> list[SplinkGroup]:
    by_owner: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_owner[r["owner_id"]].append(r)
    groups = []
    for owner_id, recs in by_owner.items():
        ids = sorted({int(r["nodeid"]) for r in recs})
        # A record is identified for comparison by name, business house and street, and ZIP (never shown in a report).
        keys: dict[int, set[tuple[str, str, str]]] = defaultdict(set)
        for r in recs:
            addr = address_key(f"{r.get('biz_house') or ''} {r.get('biz_street') or ''}")
            if addr:
                keys[int(r["nodeid"])].add((r["name"], addr, str(r.get("biz_zip") or "").strip()))
        parent = {n: n for n in ids}

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for a, b in combinations(ids, 2):
            if any(x[1:] == y[1:] and same_person_name(x[0], y[0]) for x in keys[a] for y in keys[b]):
                parent[find(a)] = find(b)
        sizes: dict[int, int] = defaultdict(int)
        for n in ids:
            sizes[find(n)] += 1
        joined = max(sizes.values())
        basis = "confirmed" if joined == len(ids) else "partial" if joined >= 2 else "name_only"
        lots = tuple(sorted({b for n in ids for b in nodes[n].bbls}))
        contacts = sorted({s for r in recs for s in (r.get("sources") or [])})
        groups.append(SplinkGroup(
            owner_id, tuple(ids), tuple(sorted({r["name"] for r in recs})), basis, joined,
            max(int(r.get("unmatched_records") or 0) for r in recs), lots, tuple(b for b in lots if b in district), tuple(contacts[:5])))
    groups.sort(key=lambda g: (-len(g.in_ad), -len(g.nodes), g.owner_id))
    return groups


def collect_provenance(run_sql: RunSql, portfolio: Portfolio, scope: Scope, ledger: Ledger,
                       hpd: HpdFindings | None = None) -> ProvenanceFindings:
    """run_sql must be the Watchline database runner (postgres_runner("WATCHLINE_DATABASE_URL"))."""
    nodes = {l.node_id: l for l in portfolio.landlords}
    params = {"nodeids": sorted(nodes)}
    stamps: list[Any] = []
    deed_groups: dict[str, set[int]] = defaultdict(set)
    for r in run_sql(queries.PROVENANCE_DEEDS, params):
        stamps.append(r.get("built_at"))
        if r["nodeid"] in nodes:
            deed_groups[r["documentid"]].add(int(r["nodeid"]))
    curated_groups: dict[str, set[int]] = defaultdict(set)
    labels: dict[str, str] = {}
    for r in run_sql(queries.PROVENANCE_CURATED, params):
        stamps.append(r.get("built_at"))
        if r["nodeid"] in nodes:
            curated_groups[r["entry_id"]].add(int(r["nodeid"]))
            labels[r["entry_id"]] = r["label"]

    company_groups: dict[str, set[int]] = defaultdict(set)
    company_roles: dict[tuple[str, int], list[str] | None] = {}
    for r in run_sql(queries.PROVENANCE_COMPANY, params):
        stamps.append(r.get("built_at"))
        if r["nodeid"] in nodes:
            company_groups[r["corporation"]].add(int(r["nodeid"]))
            company_roles[(r["corporation"], int(r["nodeid"]))] = r.get("roles")
    splink_all = run_sql(queries.PROVENANCE_SPLINK, params)
    stamps += [r.get("built_at") for r in splink_all]
    splink_rows = [r for r in splink_all if r["nodeid"] in nodes]

    district = set(scope.in_ad)
    edge_pairs = {(e.edge_type, min(e.source, e.target), max(e.source, e.target)) for e in portfolio.edges}
    links: list[ProvenanceLink] = []
    explained: set[tuple[str, int, int]] = set()
    for kind, edge_type, groups in (("deed", "CONNECTED_BY_DEED", deed_groups), ("curated", "CONNECTED_BY_CURATION", curated_groups)):
        for (a, b), refs in _pairs(groups).items():
            lots = tuple(sorted(set(nodes[a].bbls) | set(nodes[b].bbls)))
            references = tuple(sorted(refs)) if kind == "deed" else tuple(sorted(labels[r] for r in refs))
            has_edge = (edge_type, a, b) in edge_pairs
            if has_edge:
                explained.add((edge_type, a, b))
            links.append(ProvenanceLink(kind, (nodes[a].name, nodes[b].name), (a, b), references, lots,
                                        tuple(l for l in lots if l in district), has_edge))
    # Company links: one per pair of nodes; the strongest basis among their shared corporations wins.
    rank = {"owner": 3, "mixed": 2, "agent": 1, "unverified": 0}
    best: dict[tuple[int, int], tuple[str, list[str]]] = {}
    for (a, b), corps in _pairs(company_groups).items():
        bases = {}
        for c in corps:
            ra, rb = company_roles.get((c, a)), company_roles.get((c, b))
            bases[c] = _basis_from_roles(ra, rb) if ra is not None and rb is not None else _basis(c, nodes[a].bbls, nodes[b].bbls, hpd)
        top = max(bases.values(), key=rank.get)
        best[(a, b)] = (top, sorted(c for c, v in bases.items() if v == top))
    for (a, b), (basis, corps) in best.items():
        lots = tuple(sorted(set(nodes[a].bbls) | set(nodes[b].bbls)))
        has_edge = ("CONNECTED_BY_COMPANY", a, b) in edge_pairs
        if has_edge:
            explained.add(("CONNECTED_BY_COMPANY", a, b))
        links.append(ProvenanceLink("company", (nodes[a].name, nodes[b].name), (a, b), tuple(corps), lots,
                                    tuple(l for l in lots if l in district), has_edge, basis))
    links.sort(key=lambda k: (-len(k.in_ad), k.kind, k.nodes))

    unchecked = tuple(sorted(
        (a, b, t) for t, a, b in edge_pairs
        if t in ("CONNECTED_BY_DEED", "CONNECTED_BY_CURATION") and (t, a, b) not in explained
    ))
    splink = _splink_groups(splink_rows, nodes, district)
    for g in splink:
        for a, b in combinations(g.nodes, 2):
            explained.add(("CONNECTED_BY_SPLINK", a, b))
    unexplained: dict[str, int] = defaultdict(int)
    for e in portfolio.edges:
        if e.edge_type in ("CONNECTED_BY_COMPANY", "CONNECTED_BY_SPLINK") and (
                e.edge_type, min(e.source, e.target), max(e.source, e.target)) not in explained:
            unexplained[e.edge_type] += 1

    seen_company: dict[tuple, int] = {}
    for link in links:
        if link.kind == "company":
            key = (tuple(sorted(link.names)), link.references, link.basis)
            seen_company[key] = seen_company.get(key, 0) + 1
    shown_company: set[tuple] = set()
    for link in links[:MAX_ITEMS]:
        a, b = link.names
        if link.kind == "company":
            key = (tuple(sorted(link.names)), link.references, link.basis)
            if key in shown_company:
                continue
            shown_company.add(key)
        if link.kind == "deed":
            shown = ", ".join(link.references[:DOCS_SHOWN]) + (" and more" if len(link.references) > DOCS_SHOWN else "")
            claim = (f"The landlord records {a} and {b} appear together on {_plural(len(link.references), 'deed document', 'deed documents')} "
                     f"({shown}); a shared deed shows joint dealing, not common ownership.")
            source, tier = SOURCE_DEEDS, "medium"
        elif link.kind == "company":
            shown = ", ".join(link.references[:DOCS_SHOWN]) + (" and more" if len(link.references) > DOCS_SHOWN else "")
            how = {"owner": "which HPD lists as a corporate owner of buildings under both records, so the two may be run as one operation",
                   "mixed": "which HPD lists as an owner on one record's buildings and a managing agent on the other's, so this may only show a shared manager",
                   "agent": "which HPD lists as managing agent of buildings under both records, so this shows a shared manager, not common ownership",
                   "unverified": "but HPD does not show that corporation on either record's buildings, so we could not check it"}[link.basis]
            pairs = seen_company[(tuple(sorted(link.names)), link.references, link.basis)]
            many = f" ({pairs} pairs of records with these names)" if pairs > 1 else ""
            claim = (f"The landlord records {a} and {b}{many} were joined through the shared corporation {shown}, {how}. "
                     "This is an automated name match, not proof of common ownership.")
            source, tier = SOURCE_COMPANY, "medium" if link.basis == "owner" else "none"
        else:
            claim = (f"The project's curated connection list ties the landlord records {a} and {b} together "
                     f"(entry: {link.references[0]}); this is a person-made lead, not a record.")
            source, tier = SOURCE_CURATED, "medium"
        ledger.add(kind="graph_edge", claim=claim, role="operation", tier=tier, source=source,
                   query_id={"deed": queries.PROVENANCE_DEEDS, "company": queries.PROVENANCE_COMPANY}.get(link.kind, queries.PROVENANCE_CURATED).id,
                   lots=link.lots, in_ad=link.in_ad, entities=(a, b))
    for g in splink[:MAX_ITEMS]:
        shown = ", ".join(g.names[:3]) + (" and more" if len(g.names) > 3 else "")
        n = len(g.nodes)
        tail = f" The match also runs through {_plural(g.unmatched, 'other record', 'other records')} not listed here." if g.unmatched else ""
        if g.basis == "confirmed":
            claim = (f"The Splink match treats the {n} landlord records under {shown} as one person, and their HPD records share the same name "
                     f"and business address, so this appears to be one person listed under {n} owner registrations.{tail}")
            tier = "medium"
        elif g.basis == "partial":
            claim = (f"The Splink match treats {n} landlord records under {shown} as one person, but only {g.joined} of them share a name and "
                     f"business address in HPD, so the others rest on weaker matches and were not used as evidence.{tail}")
            tier = "none"
        else:
            claim = (f"The Splink match treats {n} landlord records under {shown} as one person, but their HPD records do not share a business "
                     f"address, so we could not confirm the match and did not use it as evidence.{tail}")
            tier = "none"
        contacts = ", ".join(g.sources[:3]) + (" and more" if len(g.sources) > 3 else "")
        ledger.add(kind="graph_edge", claim=claim, role="operation", tier=tier,
                   source=f"{SOURCE_SPLINK}; HPD contacts {contacts}" if contacts else SOURCE_SPLINK,
                   query_id=queries.PROVENANCE_SPLINK.id, lots=g.lots, in_ad=g.in_ad, entities=g.names)
    seen = [s for s in (_stamp(v) for v in stamps if v is not None) if s]
    differ = bool(seen) and max(seen) - min(seen) > SAME_BUILD
    return ProvenanceFindings(tuple(links), unchecked, dict(unexplained), tuple(splink), differ)
