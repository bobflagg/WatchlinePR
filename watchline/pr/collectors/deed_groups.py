"""Collector step: which district lots the latest deeds tie together.

Two lots are tied when their latest deeds (a) went to the same owner (after merging spelling variants), (b) were filed in
one ACRIS submission (the same first 13 digits of the document id, a sign the deeds were recorded together), or (c) share a
seller or co-grantor that is not a city agency or a lender. Ties are joined into groups. A group of two or more lots is medium
evidence that those lots were bought, sold or restructured together; it says nothing about who stands behind the owner
companies. Lots without a deed are left out. Only district lots are grouped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations

from watchline.pr import queries
from watchline.pr.collectors.deeds import DeedFindings
from watchline.pr.collectors.resolve_entities import ResolvedEntities
from watchline.pr.collectors.scope_ad import Scope
from watchline.pr.ledger import Ledger
from watchline.pr.names import nice_case, normalize_name
from watchline.pr.owner_types import classify

SUBMISSION_PREFIX = 13           # CRFN: 8 digits of filing date + 5 of submission number; the last 3 number the deed in it
MAX_ITEMS = 10
NOT_SELLERS = {"public", "lender"}


@dataclass(frozen=True)
class DeedGroup:
    lots: tuple[str, ...]
    owners: tuple[str, ...]         # latest deed owners, merged spellings
    reasons: tuple[str, ...]        # plain-language ties
    recorded: tuple[str, str]       # earliest and latest recording date
    documents: tuple[str, ...]


@dataclass(frozen=True)
class DeedGroups:
    groups: tuple[DeedGroup, ...]   # largest first; single-lot groups included

    @property
    def multi(self) -> tuple[DeedGroup, ...]:
        return tuple(g for g in self.groups if len(g.lots) >= 2)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def collect_deed_groups(scope: Scope, deeds: DeedFindings, resolved: ResolvedEntities, ledger: Ledger) -> DeedGroups:
    lots = [b for b in sorted(scope.in_ad) if deeds.latest[b].owner_type != "no_deed"]
    canon = lambda n: resolved.canonical.get(normalize_name(n), normalize_name(n))  # noqa: E731
    owners = {b: frozenset(canon(o) for o in deeds.latest[b].owners) for b in lots}
    sellers = {b: frozenset(g for g in (canon(x) for x in deeds.latest[b].grantors)
                            if classify(g) not in NOT_SELLERS and g not in owners[b]) for b in lots}
    submission = {}
    for b in lots:
        doc = deeds.latest[b].document_id or ""
        if re.fullmatch(r"\d{16}", doc) and not all(classify(o) == "public" for o in owners[b]):
            submission[b] = doc[:SUBMISSION_PREFIX]

    parent = {b: b for b in lots}
    ties: dict[tuple[str, str], set[str]] = {}
    shared_names: set[str] = set()

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in combinations(lots, 2):
        why = set()
        if owners[a] & owners[b]:
            why.add("the same latest owner")
        if a in submission and submission.get(a) == submission.get(b):
            why.add("deeds filed together in one submission")
        shared = sellers[a] & sellers[b]
        if shared:
            why.add("a shared seller or co-grantor")
            shared_names.update(shared)
        if why:
            ties[(a, b)] = why
            parent[find(a)] = find(b)

    members: dict[str, list[str]] = {}
    for b in lots:
        members.setdefault(find(b), []).append(b)
    groups = []
    for bbls in members.values():
        why = sorted({w for (a, b), ws in ties.items() if a in bbls and b in bbls for w in ws})
        names = sorted(n for n in shared_names if sum(n in sellers[b] for b in bbls) >= 2)
        if names:
            why = [f"{w} ({', '.join(nice_case(n) for n in names[:3])})" if w.startswith("a shared seller") else w for w in why]
        dates = sorted(d for d in (deeds.latest[b].recorded for b in bbls) if d)
        groups.append(DeedGroup(
            tuple(sorted(bbls)), tuple(sorted({o for b in bbls for o in owners[b]})), tuple(why),
            (dates[0], dates[-1]) if dates else ("", ""),
            tuple(sorted({deeds.latest[b].document_id for b in bbls if deeds.latest[b].document_id})),
        ))
    groups.sort(key=lambda g: (-len(g.lots), g.owners))
    result = DeedGroups(tuple(groups))

    for g in result.multi[:MAX_ITEMS]:
        span = g.recorded[0] if g.recorded[0] == g.recorded[1] else f"{g.recorded[0]} to {g.recorded[1]}"
        shown = ", ".join(g.owners[:4]) + (f" and {len(g.owners) - 4} more" if len(g.owners) > 4 else "")
        ids = ", ".join(g.documents[:5]) + (f" (and {len(g.documents) - 5} more)" if len(g.documents) > 5 else "")
        ledger.add(
            kind="deed", role="ownership", tier="medium", lots=g.lots, in_ad=g.lots, entities=g.owners,
            claim=(f"{_plural(len(g.lots), 'district lot', 'district lots')} are tied together by their latest deeds "
                   f"({'; '.join(g.reasons)}), recorded {span}: {shown}."),
            source=f"ACRIS deed documents: {ids}", query_id=queries.PORTFOLIO_DEEDS.id, source_date=g.recorded[1] or None,
        )
    return result
