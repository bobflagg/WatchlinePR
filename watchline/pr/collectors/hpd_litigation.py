"""Collector: who HPD named as respondent in housing litigation against the core buildings (Postgres, read-only).

HPD litigation is a government record. A respondent named for two or more core buildings, with a case opened in the last
five years on each, is a level 2 link ("a party HPD named as responsible for these buildings"): the person or company may be
an owner, a manager, a receiver or building staff, so the record does not say which. Respondent links never count as a second,
supporting link (see levels.relied_on). Older cases stay in the ledger as history and do not count toward the level.

The respondent column is free text: comma separated, with typos, "ET AL" and company suffixes that carry their own comma
("HARRISON HILLS 55, LLC"). Names are split and normalized, and near-identical spellings are merged. Nothing here prints an address.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable

from watchline.pr import queries
from watchline.pr.collectors.resolve_entities import similar_managers
from watchline.pr.ledger import Ledger
from watchline.pr.names import normalize_name

RunSql = Callable[[queries.Query, dict[str, Any]], list[dict[str, Any]]]
SOURCE = "HPD litigation"
RECENT_YEARS = 5
_SUFFIX_COMMA = re.compile(r",\s*(LLC|L L C|INC|CORP|CORPORATION|LP|LLP|CO|HDFC)\b", re.I)
_ET_AL = re.compile(r"\bET\.? ?AL\.?\b", re.I)
_LEGAL = {"LLC", "L", "C", "INC", "CORP", "CORPORATION", "CO", "COMPANY", "LP", "LLP"}


@dataclass(frozen=True)
class LitigationFindings:
    respondents: dict[str, frozenset[str]]            # merged name -> core bbls where HPD named it, any year
    recent: dict[str, frozenset[str]]                 # merged name -> core bbls with a case opened in the last five years
    cases: dict[str, tuple[dict[str, Any], ...]]      # merged name -> case rows (bbl, id, type, opened, status, harassment)
    checked: bool = True                              # False when the query failed
    rows: int = 0                                     # litigation rows found for the core buildings


def split_respondents(text: str | None) -> tuple[str, ...]:
    """'HARRISON HILLS 55, LLC,ROBERT KHOMARI' -> ('HARRISON HILLS 55 LLC', 'ROBERT KHOMARI')."""
    if not text:
        return ()
    fixed = _SUFFIX_COMMA.sub(lambda m: " " + m.group(1), _ET_AL.sub("", text))
    names = (normalize_name(part) for part in fixed.split(","))
    return tuple(dict.fromkeys(n for n in names if len(n) >= 4))


def _bare(name: str) -> str:
    return " ".join(t for t in name.split() if t not in _LEGAL)


def same_party(a: str, b: str) -> bool:
    """The same name up to a legal form ('FORDHAM FULTON REALTY' and '... REALTY CORP') or a one-letter typo ('MAIGUZO', 'MAIGUIZO')."""
    return a == b or (_bare(a) == _bare(b) != "") or similar_managers(_bare(a), _bare(b))


def merge_names(counts: Counter) -> dict[str, str]:
    """name -> merged name, the spelling used most often (ties: the longer one)."""
    names = sorted(counts)
    parent = {n: n for n in names}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if same_party(a, b):
                parent[find(a)] = find(b)
    groups: dict[str, list[str]] = {}
    for n in names:
        groups.setdefault(find(n), []).append(n)
    best = {root: max(members, key=lambda m: (counts[m], len(m))) for root, members in groups.items()}
    return {n: best[find(n)] for n in names}


def _lots(n: int) -> str:
    return f"{n} {'building' if n == 1 else 'buildings'}"


def _years_before(today: str, years: int) -> str:
    y, rest = int(today[:4]), today[4:]
    return f"{y - years:04d}{rest}"


def collect_litigation(run_sql: RunSql, core: tuple[str, ...], ledger: Ledger, today: str | None = None) -> LitigationFindings:
    today = today or date.today().isoformat()
    cutoff = _years_before(today, RECENT_YEARS)
    try:
        rows = run_sql(queries.HPD_LITIGATION, {"bbls": list(core)})
    except Exception as e:   # no connection or no table: say so and carry on
        ledger.add(kind="check", role="context", tier="none", source=SOURCE, query_id=queries.HPD_LITIGATION.id, outcome="failed",
                   claim=f"The HPD litigation lookup failed ({type(e).__name__}), so respondents are unknown")
        return LitigationFindings({}, {}, {}, False)
    split = [(r, split_respondents(r.get("respondent"))) for r in rows]
    merged = merge_names(Counter(n for _, names in split for n in names))
    lots: dict[str, set[str]] = {}
    recent: dict[str, set[str]] = {}
    cases: dict[str, list[dict[str, Any]]] = {}
    for r, names in split:
        opened = str(r["caseopendate"]) if r.get("caseopendate") else None
        for name in dict.fromkeys(merged[n] for n in names):
            lots.setdefault(name, set()).add(str(r["bbl"]))
            if opened and opened >= cutoff:
                recent.setdefault(name, set()).add(str(r["bbl"]))
            cases.setdefault(name, []).append({"bbl": str(r["bbl"]), "id": r.get("litigationid"), "type": r.get("casetype"),
                                               "opened": opened, "status": r.get("casestatus"), "harassment": r.get("findingofharassment")})
    found = LitigationFindings({n: frozenset(b) for n, b in lots.items()}, {n: frozenset(b) for n, b in recent.items() if len(b) >= 2},
                               {n: tuple(c) for n, c in cases.items()}, True, len(rows))
    shared = sorted(n for n, b in found.respondents.items() if len(b) >= 2)
    counted = 0
    for name in shared:
        cs = found.cases[name]
        ids = sorted({str(c["id"]) for c in cs if c["id"] is not None})
        dates = sorted(c["opened"] for c in cs if c["opened"])
        span = (f", in {dates[0][:4]}" if dates[0][:4] == dates[-1][:4] else f", from {dates[0][:4]} to {dates[-1][:4]}") if dates else ""
        base = (f"HPD named {name} as a respondent in {len(cs)} housing {'case' if len(cs) == 1 else 'cases'} "
                f"for {_lots(len(found.respondents[name]))} in the cluster{span}")
        counts = name in found.recent
        counted += counts
        ledger.add(
            kind="litigation", role="operation" if counts else "context", tier="medium" if counts else "none",
            source=f"{SOURCE}: {', '.join(ids[:5])}" + (" and more" if len(ids) > 5 else ""), query_id=queries.HPD_LITIGATION.id,
            lots=tuple(sorted(found.respondents[name])), entities=(name,),
            claim=base if counts else f"{base}; no case was opened in the last {RECENT_YEARS} years, so this is history and did not count toward the level",
            source_date=dates[-1] if dates else None, as_of=dates[-1] if dates else None,
        )
    sevens = [r for r in rows if (r.get("casetype") or "").strip().upper() == "7A"]
    if sevens:   # a 7A case asks the court to appoint an administrator to run the building: shown, but it sets no level
        by_lot = sorted({str(r["bbl"]) for r in sevens})
        opened = sorted(str(r["caseopendate"]) for r in sevens if r.get("caseopendate"))
        ledger.add(kind="litigation", role="context", tier="none", source=f"{SOURCE}: {', '.join(sorted({str(r['litigationid']) for r in sevens})[:5])}",
                   query_id=queries.HPD_LITIGATION.id, lots=tuple(by_lot), capacity="receiver",
                   claim=(f"HPD records {len(sevens)} 7A {'case' if len(sevens) == 1 else 'cases'} (a request for a court-appointed administrator) "
                          f"for {_lots(len(by_lot))} in the cluster" + (f", the latest opened in {opened[-1][:4]}" if opened else "")
                          + "; this shows who may run a building, not who owns it, and it did not count toward the level"),
                   source_date=opened[-1] if opened else None, as_of=opened[-1] if opened else None)
    elif rows:
        ledger.add(kind="check", role="context", tier="none", source=SOURCE, query_id=queries.HPD_LITIGATION.id, outcome="none_found",
                   claim="No 7A case (a request for a court-appointed administrator) was found for the cluster's buildings in HPD litigation records")
    if not rows:
        ledger.add(kind="check", role="context", tier="none", source=SOURCE, query_id=queries.HPD_LITIGATION.id, outcome="not_in_data",
                   claim="No HPD litigation was found for the cluster's buildings")
    elif not shared:
        ledger.add(kind="check", role="context", tier="none", source=SOURCE, query_id=queries.HPD_LITIGATION.id, outcome="none_found",
                   claim=f"No respondent was named for two or more of the cluster's buildings in {len(rows)} HPD litigation records")
    return found
