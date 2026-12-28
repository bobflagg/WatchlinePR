"""The whole analysis, from the databases to a verdict, as one plain function the graph nodes call.

`analyze` builds a fresh ledger every time, so a reviewer's decisions (count HDFC + LLC lots as network, treat two
names as one) are applied by running it again. Queries are cached per run (see `cached`), so a re-run costs nothing.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from typing import Any, Callable

from watchline.pr import queries
from watchline.pr.collectors.acris_links import FinancingCluster, collect_acris_links
from watchline.pr.collectors.address_hubs import AddressFindings, collect_address_hubs
from watchline.pr.collectors.compute_shares import Shares, compute_shares
from watchline.pr.collectors.deed_groups import DeedGroups, collect_deed_groups
from watchline.pr.collectors.deeds import DeedFindings, collect_deeds
from watchline.pr.collectors.dos import collect_dos
from watchline.pr.collectors.hpd_litigation import collect_litigation
from watchline.pr.research_run import is_order_lead, lead_url, replay
from watchline.pr.collectors.footprints import collect_footprints, collect_manager_footprints
from watchline.pr.collectors.hpd_roles import HpdFindings, collect_hpd_roles
from watchline.pr.collectors.load_portfolio import Portfolio, load_portfolio
from watchline.pr.collectors.provenance import ProvenanceFindings, collect_provenance
from watchline.pr.collectors.resolve_entities import Merge, ResolvedEntities, resolve_entities
from watchline.pr.collectors.scope_ad import Scope, scope_ad
from watchline.pr.ledger import Ledger
from watchline.pr.levels import LevelResult, as_verdict, assess_cluster
from watchline.pr.names import normalize_name
from watchline.pr.rubric import Verdict, rubric

Run = Callable[[queries.Query, dict[str, Any]], list[dict[str, Any]]]


@dataclass(frozen=True)
class Runners:
    cypher: Run      # Neo4j, read-only
    sql: Run         # justfix Postgres (nycdb), read-only
    watchline: Run   # Watchline Postgres (build and provenance tables), read-only


@dataclass(frozen=True)
class Decisions:
    """What the reviewer has decided so far; each changes the numbers, so the analysis runs again."""
    hdfc_llc_as_network: bool = False
    merges: tuple[tuple[str, ...], ...] = ()
    orders: tuple[tuple[str, str], ...] = ()   # (name, URL) of a court order the reviewer confirmed covers the cluster's buildings


@dataclass
class Analysis:
    portfolio: Portfolio
    scope: Scope
    deeds: DeedFindings
    hpd: HpdFindings
    hubs: AddressFindings
    acris: tuple[FinancingCluster, ...]
    prov: ProvenanceFindings
    deed_groups: DeedGroups
    resolved: ResolvedEntities
    shares: Shares
    verdict: Verdict
    ledger: Ledger
    decisions: Decisions = field(default_factory=Decisions)
    doc_dates: dict[str, str] = field(default_factory=dict)   # deed document id -> date signed (ISO)
    levels: LevelResult | None = None                         # set when a cluster was given (see levels.py)


def cached(run: Run) -> Run:
    """Remember each query's rows for the life of one run. Rows are never modified by the collectors."""
    memo: dict[tuple[str, str], list[dict[str, Any]]] = {}

    def wrapper(query: queries.Query, params: dict[str, Any]) -> list[dict[str, Any]]:
        key = (query.id, json.dumps(params, sort_keys=True, default=str))
        if key not in memo:
            memo[key] = run(query, params)
        return memo[key]

    wrapper.close = getattr(run, "close", lambda: None)  # type: ignore[attr-defined]
    return wrapper


def cached_runners(runners: Runners) -> Runners:
    return Runners(cached(runners.cypher), cached(runners.sql), cached(runners.watchline))


def apply_merges(resolved: ResolvedEntities, groups: tuple[tuple[str, ...], ...], ledger: Ledger) -> ResolvedEntities:
    """Merges the reviewer ordered. The first name of each group becomes the canonical name."""
    canonical = dict(resolved.canonical)
    merges = list(resolved.merges)
    proposals = list(resolved.proposals)
    for group in groups:
        names = tuple(normalize_name(n) for n in group)
        target = canonical.get(names[0], names[0])
        for name in names:
            for seen, now in list(canonical.items()):
                if now == canonical.get(name, name):
                    canonical[seen] = target
            canonical[name] = target
        proposals = [p for p in proposals if {normalize_name(n) for n in p.names} != set(names)]
        kind = "company" if any(w in names[0].split() for w in ("LLC", "INC", "CORP", "HDFC", "LP")) else "person"
        merges.append(Merge(names, target, kind, "the reviewer decided they are the same", "Reviewer answer at the terminal"))
        ledger.add(kind="merge", claim=f"Treated as one {kind}, by the reviewer's decision: {' and '.join(names)}.",
                   role="context", tier="none", source="Reviewer answer at the terminal", query_id="human",
                   entities=names, made_by="human")
    return replace(resolved, canonical=canonical, merges=tuple(merges), proposals=tuple(proposals))


def _doc_dates(runners: Runners, deeds: DeedFindings) -> dict[str, str]:
    ids = sorted({d.document_id for d in deeds.latest.values() if d.document_id})
    if not ids:
        return {}
    rows = runners.sql(queries.ACRIS_DOC_DATES, {"documentids": ids})
    return {r["documentid"]: str(r["docdate"])[:10] for r in rows if r.get("docdate")}


class ClusterError(ValueError):
    """The cluster's core buildings are not all district lots of the portfolio."""


def analyze(portfolio_id: str, ad: str | int, runners: Runners, decisions: Decisions = Decisions(),
            cluster: tuple[str, ...] | None = None, leads: tuple[dict, ...] = (), today: str | None = None,
            research: tuple[dict, ...] = ()) -> Analysis:
    ledger = Ledger()
    portfolio = load_portfolio(runners.cypher, portfolio_id)
    scope = scope_ad(runners.sql, portfolio, ad, ledger)
    deeds = collect_deeds(runners.cypher, portfolio, scope, ledger)
    hpd = collect_hpd_roles(runners.sql, portfolio, scope, ledger)
    acris = collect_acris_links(runners.sql, portfolio, scope, ledger)
    hubs = collect_address_hubs(runners.cypher, portfolio, scope, ledger)
    prov = collect_provenance(runners.watchline, portfolio, scope, ledger, hpd)
    resolved = resolve_entities(portfolio, scope, deeds, hpd, hubs, ledger)
    if decisions.merges:
        resolved = apply_merges(resolved, decisions.merges, ledger)
    if decisions.hdfc_llc_as_network:
        latest = {b: replace(d, owner_type="hdfc") if d.owner_type == "hdfc_plus_llc" else d for b, d in deeds.latest.items()}
        deeds = replace(deeds, latest=latest)
    shares = compute_shares(portfolio, scope, deeds, hpd, resolved, ledger)
    groups = collect_deed_groups(scope, deeds, resolved, ledger)
    verdict = rubric(scope, shares, hubs, acris, prov, resolved, ledger, groups)
    levels = None
    if cluster:
        core = tuple(dict.fromkeys(str(b) for b in cluster))
        bad = [b for b in core if b not in set(scope.in_ad)]
        if len(core) < 2 or bad:
            raise ClusterError(f"core buildings must be 2 or more district lots of portfolio {portfolio_id}; not found in the district: {bad or core}")
        footprints = collect_footprints(runners.sql, hpd, ledger)
        manager_footprints = collect_manager_footprints(runners.sql, hpd, core, ledger)
        litigation = collect_litigation(runners.sql, core, ledger, today)
        replay(ledger, research)   # items the research made earlier (never searched again here)
        confirmed = [i for i in ledger.items if is_order_lead(i) and (i.entities[0] if i.entities else "", lead_url(i)) in set(decisions.orders)]
        levels = assess_cluster(core, portfolio, shares, deeds, hpd, hubs, acris, prov, groups, resolved, footprints, ledger,
                                manager_footprints, litigation, tuple(confirmed))
        collect_dos(runners.cypher, core, deeds, hpd, resolved, ledger)
        ledger.add(kind="check", role="context", tier="none", source="Not checked in this review", query_id="derived",
                   claim=("HPD housing litigation was checked. Supreme Court dockets and receivership orders were not, so a "
                          "court-appointed receiver cannot be ruled in or out"),
                   outcome="not_checked")
        for lead in leads:   # claims from sources that are not a court order or an HPD record: leads, never evidence
            who = resolved.canonical.get(normalize_name(lead["entity"]), normalize_name(lead["entity"]))
            low = lead["claim"].lower()
            ledger.add(kind="lead", role="context", tier="none", made_by="human", query_id="lead", entities=(who,),
                       source=f"Lead, not verified: {lead['source']}", claim=f"{who}: {lead['claim'].strip()}",
                       capacity="receiver" if "receiver" in low else "operator" if any(w in low for w in ("manag", "operat")) else None)
        verdict = as_verdict(levels, len(scope.in_ad), ledger)
    return Analysis(portfolio, scope, deeds, hpd, hubs, acris, prov, groups, resolved, shares, verdict, ledger, decisions,
                    _doc_dates(runners, deeds), levels)
