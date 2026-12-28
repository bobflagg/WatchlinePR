"""Collector: New York Department of State (DOS) filings for the companies on a cluster's core buildings (Neo4j, read-only).

Design: specs/dos-collector.md. A DOS record matches a name only, and a name can have several records, so everything
here is a lead: it never creates or raises a level. A process address that 20 or more DOS entities share is a hub and is
never used; a shared process name counts only with a shared, non-hub process address. A process name that looks like a
person is not printed (the no-home-address rule).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations
from typing import Any, Callable

from watchline.pr import queries
from watchline.pr.collectors.deeds import DeedFindings
from watchline.pr.collectors.hpd_roles import HpdFindings
from watchline.pr.collectors.resolve_entities import ResolvedEntities, abbreviation_key
from watchline.pr.ledger import Ledger
from watchline.pr.names import normalize_name
from watchline.pr.owner_types import classify

RunCypher = Callable[[queries.Query, dict[str, Any]], list[dict[str, Any]]]
HUB_ENTITIES = 20
SOURCE = "NY Department of State filings in the justfix KG (name match, a lead)"
HDFC_ENDINGS = (" HOUSING DEVELOPMENT FUND CORPORATION", " HOUSING DEVELOPMENT FUND COMPANY")


@dataclass(frozen=True)
class DosFindings:
    records: dict[str, tuple[dict[str, Any], ...]]    # our name -> DOS records with that name (several: ambiguous)
    missing: tuple[str, ...]                          # names with no record
    shared: tuple[tuple[str, str, str], ...]          # (name, name, process name) with a shared, non-hub process address
    failed: bool = False


def _names(names: list[str]) -> str:
    return ", ".join(names[:-1]) + f" and {names[-1]}" if len(names) > 1 else names[0]


def dos_keys(name: str) -> list[str]:
    """DOS spells street words and HDFC out in full; look up the name as we have it and in those forms."""
    keys = [name, abbreviation_key(name)]
    if name.endswith(" HDFC"):
        stem = abbreviation_key(name[: -len(" HDFC")])
        keys += [stem + e for e in HDFC_ENDINGS]
    return list(dict.fromkeys(k for k in keys if k))


def lookup_names(core: tuple[str, ...], deeds: DeedFindings, hpd: HpdFindings, resolved: ResolvedEntities) -> list[str]:
    """Company-like names on the core buildings: latest deed owners, HPD owner companies, managers (canonical spellings)."""
    names = {n for b in core for n in deeds.latest[b].owners}
    names |= {n for b in core for n in hpd.owner_companies.get(b, ())}
    names |= {n for n, lots in hpd.manager_side.items() if set(lots) & set(core)}
    canon = {resolved.canonical.get(n, n) for n in names}
    return sorted(n for n in canon | names if n and classify(n) != "individual")


def _process_name(rec: dict[str, Any]) -> str:
    return normalize_name(rec.get("processName") or "")


def _agent_key(rec: dict[str, Any]) -> str:
    """The process agent without the firm after a dash ("MICHAEL BOLLAG, ESQ. - GOLDFARB & FLEECE LLP" -> "MICHAEL BOLLAG ESQ")."""
    return normalize_name((rec.get("processName") or "").split(" - ")[0])


def _agent_words(agent: str) -> str:
    """How a shared process agent is described: an attorney or a person is never named; a business may be."""
    if re.search(r"\bESQ\b|\bATTORNEY\b", agent):
        return "an attorney"
    return "an individual" if classify(agent) == "individual" else agent.title()


def collect_dos(run_cypher: RunCypher, core: tuple[str, ...], deeds: DeedFindings, hpd: HpdFindings,
                resolved: ResolvedEntities, ledger: Ledger) -> DosFindings:
    names = lookup_names(core, deeds, hpd, resolved)
    if not names:
        return DosFindings({}, (), ())
    key_of = {k: n for n in names for k in dos_keys(n)}
    try:
        rows = run_cypher(queries.DOS_BY_NAMEKEY, {"keys": sorted(key_of)})
    except Exception as e:   # no DosEntity, no connection: say so and carry on
        ledger.add(kind="check", role="context", tier="none", source=SOURCE, query_id=queries.DOS_BY_NAMEKEY.id, outcome="failed",
                   claim=f"The DOS lookup failed ({type(e).__name__}), so DOS filings are unknown")
        return DosFindings({}, (), (), True)
    by_name: dict[str, dict[str, dict[str, Any]]] = {}
    for r in rows:
        by_name.setdefault(key_of[r["nameKey"]], {})[r.get("dosId") or r["nameKey"]] = r   # one record per DOS id
    records = {n: tuple(by.values()) for n, by in by_name.items()}
    missing = tuple(n for n in names if n not in records)
    for name, recs in sorted(records.items()):
        dates = sorted(str(r["filingDate"])[:10] for r in recs if r.get("filingDate") and r["filingDate"] != "None")
        kinds = sorted({str(r.get("entityType") or "unknown type").lower() for r in recs})
        if len(recs) == 1:
            claim = f"One DOS filing has the name {name} ({kinds[0]}{', filed ' + dates[0] if dates else ''})."
        else:
            claim = f"{len(recs)} DOS filings share the name {name} ({'; '.join(kinds)}); we did not pick one."
        ledger.add(kind="dos", role="context", tier="none", source=SOURCE, query_id=queries.DOS_BY_NAMEKEY.id, entities=[name],
                   claim=claim, source_date=dates[-1] if dates else None, as_of=dates[-1] if dates else None)
    if missing:
        names_shown = sorted({resolved.canonical.get(n, n) for n in missing})   # one name per merged spelling
        shown = ", ".join(names_shown[:6]) + (f" and {len(names_shown) - 6} more" if len(names_shown) > 6 else "")
        ledger.add(kind="check", role="context", tier="none", source=SOURCE, query_id=queries.DOS_BY_NAMEKEY.id, outcome="none_found",
                   claim=f"No DOS filing was found under {len(names_shown)} {'name' if len(names_shown) == 1 else 'names'} ({shown})")
    shared: list[tuple[str, str, str]] = []
    for a, b in combinations(sorted(records), 2):
        for ra in records[a]:
            hit = next((rb for rb in records[b] if _process_name(ra) and _process_name(ra) == _process_name(rb)
                        and ra.get("processAddress") and ra.get("processAddress") == rb.get("processAddress")
                        and int(ra.get("processAddressEntities") or 0) < HUB_ENTITIES), None)
            if hit:
                who = _process_name(ra)
                shared.append((a, b, who))
                shown = f" ({_agent_words(_agent_key(ra))})"
                ledger.add(kind="dos", role="context", tier="none", source=SOURCE, query_id=queries.DOS_BY_NAMEKEY.id, entities=[a, b],
                           claim=f"DOS filings for {a} and {b} list the same process agent{shown} at the same address; a name-match lead, not a link.")
                break
    # Weaker leads, worded as such: the same process agent at addresses many entities share (often a law firm), and
    # companies filed on the same day. Neither is a link, and neither changes a level.
    strict = {frozenset((a, b)) for a, b, _ in shared}
    by_agent: dict[str, set[str]] = {}
    by_day: dict[tuple[str, str], set[str]] = {}
    for name, recs in records.items():
        for r in recs:
            if _agent_key(r):
                by_agent.setdefault(_agent_key(r), set()).add(name)
            if r.get("filingDate") and r["filingDate"] != "None":
                by_day.setdefault((str(r["filingDate"])[:10], str(r.get("jurisdiction") or "")), set()).add(name)
    for agent, group in sorted(by_agent.items()):
        if len(group) >= 2 and any(frozenset(p) not in strict for p in combinations(sorted(group), 2)):
            ledger.add(kind="dos", role="context", tier="none", source=SOURCE, query_id=queries.DOS_BY_NAMEKEY.id, entities=sorted(group),
                       claim=(f"DOS filings for {_names(sorted(group))} list the same process agent ({_agent_words(agent)}), at addresses "
                              "many other entities also use, so it may be a law firm or filing service; a name-match lead, not a link."))
    for (day, _), group in sorted(by_day.items()):
        if len(group) >= 2:
            ledger.add(kind="dos", role="context", tier="none", source=SOURCE, query_id=queries.DOS_BY_NAMEKEY.id, entities=sorted(group),
                       claim=f"DOS filings for {_names(sorted(group))} were all filed on {day}; a name-match lead, not a link.", source_date=day, as_of=day)
    return DosFindings(records, missing, tuple(shared))
