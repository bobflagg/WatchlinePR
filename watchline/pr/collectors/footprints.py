"""Collector: how many lots each named person is registered for at HPD, citywide (Postgres, read-only).

Feeds the reach test in specs/rubric-thresholds.md: a person registered for a very large number of lots looks like a
manager or court-appointed receiver, not an owner. A person the query does not find keeps the count of this portfolio's
lots, which is a lower bound, and the ledger records that as a check.
"""

from __future__ import annotations

from typing import Any, Callable

from watchline.pr import queries
from watchline.pr.collectors.hpd_roles import HpdFindings
from watchline.pr.ledger import Ledger

RunSql = Callable[[queries.Query, dict[str, Any]], list[dict[str, Any]]]


def collect_footprints(run_sql: RunSql, hpd: HpdFindings, ledger: Ledger) -> dict[str, int]:
    """person name -> lots registered citywide as head officer or individual owner."""
    names = sorted(hpd.principals)
    if not names:
        return {}
    found = {r["name"]: int(r["lots"]) for r in run_sql(queries.HPD_PERSON_FOOTPRINT, {"names": names})}
    missing = [n for n in names if n not in found]
    if missing:
        ledger.add(
            kind="check", role="context", tier="none", source="HPD registrations", query_id=queries.HPD_PERSON_FOOTPRINT.id,
            claim=(f"No citywide HPD count was found for {len(missing)} named "
                   f"{'person' if len(missing) == 1 else 'people'} ({', '.join(missing[:5])}); the count of this portfolio's lots is used instead."),
            outcome="not_in_data",
        )
    return {n: found.get(n, len(hpd.principals[n])) for n in names}


def collect_manager_footprints(run_sql: RunSql, hpd: HpdFindings, core: tuple[str, ...], ledger: Ledger) -> dict[str, int]:
    """manager name (exact spelling) -> lots registered citywide as agent or site manager. Only managers on two or more core buildings."""
    names = sorted(n for n, lots in hpd.manager_side.items() if len(set(lots) & set(core)) >= 2)
    if not names:
        return {}
    found = {r["name"]: int(r["lots"]) for r in run_sql(queries.HPD_MANAGER_FOOTPRINT, {"names": names})}
    missing = [n for n in names if n not in found]
    if missing:
        ledger.add(
            kind="check", role="context", tier="none", source="HPD registrations", query_id=queries.HPD_MANAGER_FOOTPRINT.id,
            claim=(f"No citywide HPD count was found for {len(missing)} managing "
                   f"{'agent' if len(missing) == 1 else 'agents'} ({', '.join(missing[:5])})."),
            outcome="not_in_data",
        )
    return found
