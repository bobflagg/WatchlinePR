"""Candidate masked addresses from the NY Department of State's active corporations (dos_active_corporations).

An address that many entities give as their DOS process address (where legal papers are sent) is usually a registered-agent
or filing service, so landlords linked only by it are not one operation. This module counts entities per building, keeps the
buildings that HPD also lists as a business address (anything else cannot merge landlords in the build), and returns rows in
the layout of masked_addresses.csv. It decides nothing: every row is `unreviewed` and goes through the triage and the reviewer.

Read-only. The DOS query is heavy (4 million rows): run it on a connection without a statement timeout (the script does).
"""

from __future__ import annotations

import re
from typing import Any, Callable

from watchline.pr.masked_triage import COMPASS
from watchline.pr.queries import Query

Runner = Callable[[Query, dict[str, Any]], list[dict[str, Any]]]

LIST_COLUMNS = ("address", "zip", "city_state", "match", "kind", "note", "basis", "dos_process_entities",
                "hpd_agent_registrations", "sources", "snapshot_id", "review_status")

# Street spelling is reduced to house number plus the first two street words, with STREET/AVENUE shortened and a trailing
# suite word dropped, so '28 LIBERTY ST.' and '28 LIBERTY STREET' count together. Suites are not separated here: a suite
# that needs its own row is a later, reviewed decision.
DOS_HUBS = Query(
    "Q-dos-hubs",
    r"""
WITH d AS (
  SELECT dosid, dosprocessname,
         regexp_match(upper(trim(regexp_replace(dosprocessaddress1, '[.,#]', ' ', 'g'))),
                      '^(\d+[A-Z]?(?:-\d+)?)\s+(\S+(?:\s+\S+)?)') AS m,
         left(dosprocesszip, 5) AS zip
  FROM dos_active_corporations
  WHERE dosprocessaddress1 ~ '^\s*\d'
), k AS (
  SELECT m[1] AS house,
         regexp_replace(regexp_replace(regexp_replace(m[2], '\mSTREET\M', 'ST'), '\mAVENUE\M', 'AVE'),
                        '\s+(STE|SUITE|UNIT|FL|FLOOR|RM|ROOM|APT|SUI)$', '') AS street,
         zip, dosid, dosprocessname
  FROM d WHERE m IS NOT NULL
)
SELECT house, street, zip, count(DISTINCT dosid) AS entities,
       mode() WITHIN GROUP (ORDER BY dosprocessname) AS top_name
FROM k
GROUP BY house, street, zip
HAVING count(DISTINCT dosid) >= %(min_entities)s
ORDER BY entities DESC
""",
)

HPD_HOUSES = Query(
    "Q-dos-hpd-business-addresses",
    r"""
SELECT DISTINCT businesshousenumber AS house, left(businesszip, 5) AS zip,
       upper(split_part(trim(businessstreetname), ' ', 1)) AS first_word
FROM hpd_contacts
WHERE businesshousenumber = ANY(%(houses)s)
""",
)


def _first_word(street: str) -> str:
    w = street.split(" ")[0]
    return COMPASS.get(w, w)


def candidates(run_sql: Runner, *, min_entities: int = 20, snapshot: str) -> tuple[list[dict[str, str]], dict[str, int]]:
    """(list rows, counts). Rows are the DOS hubs that HPD also lists as a business address, biggest first."""
    hubs = run_sql(DOS_HUBS, {"min_entities": min_entities})
    houses = sorted({h["house"] for h in hubs})
    seen = {(r["house"], r["zip"], COMPASS.get(r["first_word"], r["first_word"]))
            for r in (run_sql(HPD_HOUSES, {"houses": houses}) if houses else [])}
    rows: list[dict[str, str]] = []
    for h in hubs:
        if (h["house"], h["zip"], _first_word(h["street"])) not in seen:
            continue
        name = re.sub(r"\s+", " ", (h.get("top_name") or "")).strip()
        row = {c: "" for c in LIST_COLUMNS}
        row.update(address=f"{h['house']} {h['street']}", zip=h["zip"] or "", match="building", kind="unknown",
                   basis=(f"most common process name: {name}; " if name else "") + f"{h['entities']:,} entities",
                   dos_process_entities=str(h["entities"]), sources="dos_process", snapshot_id=snapshot,
                   review_status="unreviewed")
        rows.append(row)
    return rows, {"dos_hubs": len(hubs), "in_hpd": len(rows)}
