"""Triage for the masked-address lists of the Watchline build (who-owns-what/portfoliograph/data).

A masked address is one that many unrelated landlords use (management office, agent, mail drop), so a shared
address says nothing about common ownership. Wrongly leaving a hub unmasked merges unrelated landlords into one
portfolio. Wrongly masking one operator's own office hides links that are real, which costs more, so the rules
below start strict and send everything unclear to a person.

For every address (existing list rows plus candidates found in HPD) this computes:
  * HPD: how many buildings list the address and how many different officer/owner and agent surnames
    (hpd_contacts, matched by house number and the first street word);
  * graph: how many Landlord nodes use it, how many are masked, how many portfolios they sit in, and how many
    separate groups they form when address edges are ignored (the independence test). Counting portfolios is
    not enough for an unmasked address, because the address edges have already merged its landlords.

The list is one file, masked_addresses.csv. A `match=suite` row masks one exact address string, suite included, so its
graph counts use that string alone; a `building` row (or a blank `match`) is counted by building prefix.

Read-only. Nothing here writes to a database or to the list; scripts/apply_masked_decisions.py does the write-back.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from watchline.pr.queries import Query

Runner = Callable[[Query, dict[str, Any]], list[dict[str, Any]]]

COMPASS = {"E": "EAST", "W": "WEST", "N": "NORTH", "S": "SOUTH"}
_FULL = set(COMPASS.values())
_ORDINAL = re.compile(r"^(\d+)(?:ST|ND|RD|TH)$")
_HYPHEN = re.compile(r"^(\d+)-(\d+)\s+(.*)$")
_SPLIT = re.compile(r"^(\d+)\s+(\d{1,2})\s+(\d.*)$")  # '43 10 11TH ST' is 43-10 11th St
_OFFICER_TYPES = "('HeadOfficer', 'Officer', 'IndividualOwner')"

BUCKETS = (
    "REVIEW",
    "REVIEW: possibly over-masked",
    "REVIEW: partly masked",
    "AUTO MASK (strict)",
    "KEEP MASKED",
    "HOLD (one operator?)",
    "NO EFFECT",
)
COLUMNS = (
    "bucket", "why", "status", "origin", "address", "zip", "city_state", "note",
    "graph_nodes", "graph_names", "graph_portfolios", "masked_nodes", "independent_groups",
    "hpd_buildings", "officer_surnames", "agent_surnames", "decision", "reason",
    # what the list already records about the row (blank for candidates)
    "match", "list_kind", "dos_process_entities", "hpd_agent_registrations", "basis", "review_status",
)


@dataclass(frozen=True)
class Thresholds:
    auto_nodes: int = 15            # candidate: at least this many landlord nodes at the address
    auto_groups: int = 15           # ... and this many independent groups
    auto_ratio: float = 0.7         # ... and independent groups / nodes at least this
    auto_surnames: int = 20         # ... and this many officer/owner surnames in HPD
    keep_groups: int = 10           # masked row stays if it has at least this many independent groups
    hold_groups: int = 4            # candidate with this few groups or fewer looks like one operator
    hold_surnames: int = 5          # ... or this few officer surnames
    partly_unmasked: int = 3        # masked row where at least this many nodes are not masked is flagged


# ---------- address keys ----------

@dataclass(frozen=True)
class Parsed:
    house: str  # '38-15' keeps its hyphen (the graph's form)
    w1: str
    w2: str


def _ordinal(word: str) -> str:
    m = _ORDINAL.match(word)
    return m.group(1) if m else word


def parse(address: str) -> Parsed:
    a = address.upper().strip()
    m = _HYPHEN.match(a) or _SPLIT.match(a)
    if m:
        house, rest = f"{m.group(1)}-{m.group(2)}", m.group(3)
    else:
        first, _, rest = a.partition(" ")
        house = "1" if first == "ONE" else first
    tokens = re.sub(r"[^A-Z0-9 ]", " ", rest).split()
    w1 = _ordinal(tokens[0]) if tokens else ""
    w2 = _ordinal(tokens[1]) if len(tokens) > 1 else ""
    return Parsed(house, COMPASS.get(w1, w1), w2)


def graph_prefix(address: str) -> str:
    """The start of the graph's businessAddress for this building: '244 WEST 54', '909 THIRD', '38-15 149'."""
    p = parse(address)
    return f"{p.house} {p.w1} {p.w2}".strip() if p.w1 in _FULL else f"{p.house} {p.w1}".strip()


def hpd_key(address: str) -> str:
    """House number | first street word | suffix; the same key the SQL below builds from hpd_contacts."""
    p = parse(address)
    hn = re.sub(r"\D", "", p.house)
    if re.fullmatch(r"\d+", p.w1):
        sfx = p.w2[:1]
    elif p.w1 in _FULL:
        m = re.match(r"\d+", p.w2)
        sfx = m.group(0) if m else p.w2[:1]
    else:
        sfx = ""
    return f"{hn}|{p.w1}|{sfx}"


# ---------- queries ----------

_HPD_CTE = r"""
WITH c AS (
  SELECT registrationid, type, upper(lastname) AS ln, left(businesszip, 5) AS zip,
         businesshousenumber AS house,
         regexp_replace(businesshousenumber, '\D', '', 'g') AS hn,
         upper(trim(businessstreetname)) AS street,
         CASE split_part(upper(trim(businessstreetname)), ' ', 1)
              WHEN 'E' THEN 'EAST' WHEN 'W' THEN 'WEST' WHEN 'N' THEN 'NORTH' WHEN 'S' THEN 'SOUTH'
              ELSE regexp_replace(split_part(upper(trim(businessstreetname)), ' ', 1), '^(\d+)(ST|ND|RD|TH)$', '\1')
         END AS w1,
         split_part(upper(trim(businessstreetname)), ' ', 2) AS w2
  FROM hpd_contacts
  WHERE businesshousenumber <> ''
),
k AS (
  SELECT *, hn || '|' || w1 || '|' ||
         CASE WHEN w1 ~ '^\d+$' THEN left(w2, 1)
              WHEN w1 IN ('EAST', 'WEST', 'NORTH', 'SOUTH') THEN coalesce(substring(w2 from '^\d+'), left(w2, 1))
              ELSE '' END AS key
  FROM c
)
"""

_OFFICERS = f"count(DISTINCT ln) FILTER (WHERE type IN {_OFFICER_TYPES} AND ln <> '')"
_AGENTS = "count(DISTINCT ln) FILTER (WHERE type = 'Agent' AND ln <> '')"

HPD_STATS = Query(
    "Q-masked-hpd-stats",
    _HPD_CTE + f"""
SELECT key, count(DISTINCT registrationid) AS buildings, {_OFFICERS} AS officer_surnames, {_AGENTS} AS agent_surnames
FROM k WHERE key = ANY(%(keys)s)
GROUP BY key
""",
)

HPD_CANDIDATES = Query(
    "Q-masked-hpd-candidates",
    _HPD_CTE + f"""
SELECT key, house, street, zip, count(DISTINCT registrationid) AS buildings, {_OFFICERS} AS officer_surnames
FROM k WHERE zip <> ''
GROUP BY key, house, street, zip
HAVING count(DISTINCT registrationid) >= %(min_buildings)s AND {_OFFICERS} >= %(min_surnames)s
""",
)

GRAPH_COUNTS = Query(
    "Q-masked-graph-counts",
    """
UNWIND $ps AS p
MATCH (l:Landlord)
WHERE l.businessAddress STARTS WITH p + ' ' OR l.businessAddress STARTS WITH p + ','
OPTIONAL MATCH (l)-[:IN_PORTFOLIO]->(pf:Portfolio)
RETURN p, count(DISTINCT l) AS nodes, count(DISTINCT l.name) AS names, count(DISTINCT pf) AS portfolios,
       count(DISTINCT CASE WHEN l.isMasked THEN l END) AS masked_nodes
""",
)

# Groups among the landlord nodes at an address, ignoring address edges: two nodes are together when the other edge
# types (record matching, name, deed, company, curation) join them within three steps. Each node is labelled with
# the smallest element id (a string) it reaches, so the number of distinct labels approximates the number of groups.
GRAPH_GROUPS = Query(
    "Q-masked-graph-groups",
    """
UNWIND $ps AS p
MATCH (l:Landlord)
WHERE l.businessAddress STARTS WITH p + ' ' OR l.businessAddress STARTS WITH p + ','
WITH p, collect(l) AS ls
UNWIND ls AS a
OPTIONAL MATCH (a)-[:CONNECTED_BY_SPLINK|CONNECTED_BY_NAME|CONNECTED_BY_DEED|CONNECTED_BY_COMPANY|CONNECTED_BY_CURATION*1..3]-(b:Landlord)
WHERE b IN ls AND b <> a
WITH p, a, [elementId(a)] + collect(DISTINCT elementId(b)) AS ids
WITH p, a, reduce(m = elementId(a), x IN ids | CASE WHEN x < m THEN x ELSE m END) AS label
RETURN p, count(a) AS nodes, count(DISTINCT label) AS groups
""",
)


# A suite row masks one exact address string (suite included), so its nodes are counted by that string alone,
# not by the building prefix the other rows use. Same two queries with the exact-match condition.
_PREFIX_WHERE = "WHERE l.businessAddress STARTS WITH p + ' ' OR l.businessAddress STARTS WITH p + ','"
_EXACT_WHERE = "WHERE l.businessAddress STARTS WITH p + ','"
GRAPH_COUNTS_EXACT = Query("Q-masked-graph-counts-exact", GRAPH_COUNTS.text.replace(_PREFIX_WHERE, _EXACT_WHERE))
GRAPH_GROUPS_EXACT = Query("Q-masked-graph-groups-exact", GRAPH_GROUPS.text.replace(_PREFIX_WHERE, _EXACT_WHERE))


# ---------- reading the lists ----------

@dataclass
class Row:
    status: str          # 'existing' or 'candidate'
    origin: str
    address: str
    zip: str = ""
    city_state: str = ""
    note: str = ""
    match: str = ""      # "suite" (one exact address string) or "building" (a whole building); blank means building
    list_kind: str = ""  # the list's `kind` column: management_office, registered_agent, law_firm, unknown, or blank
    dos_process_entities: str = ""    # evidence columns of the list, copied through to the review file
    hpd_agent_registrations: str = ""
    basis: str = ""
    review_status: str = ""


MATCH_VALUES = ("", "building", "suite")


def read_lists(data_dir: Path, *, as_candidates: bool = False) -> list[Row]:
    """Read data_dir/masked_addresses.csv, the one list. A `match` other than building, suite or blank stops the run,
    as it does in the build. With as_candidates the rows are proposals (a staging list for a rebuild), not masks in force:
    they get the strict candidate rules instead of the keep-what-is-there ones."""
    rows: list[Row] = []
    with (data_dir / "masked_addresses.csv").open(newline="", encoding="utf-8") as f:
        for n, r in enumerate(csv.DictReader(f), start=2):
            match = (r.get("match") or "").strip().lower()
            if match not in MATCH_VALUES:
                raise ValueError(f"masked_addresses.csv line {n}: match must be building or suite, got {match!r}")
            rows.append(Row("candidate" if as_candidates else "existing", f"masked_addresses.csv:{match or 'building'}", r["address"], r.get("zip", ""),
                            r.get("city_state", ""), r.get("note", ""), match, r.get("kind", ""),
                            r.get("dos_process_entities", ""), r.get("hpd_agent_registrations", ""), r.get("basis", ""),
                            r.get("review_status", "")))
    return rows


# ---------- classification ----------

def classify(status: str, nodes: int, portfolios: int, masked: int, groups: int | None, officers: int | None,
             t: Thresholds = Thresholds()) -> tuple[str, str, int]:
    """(bucket, reason, independent groups). Unclear cases go to a person; masking is proposed only on strong signals."""
    if nodes == 0:
        return "NO EFFECT", "no landlord nodes at this address in the graph (harmless; could be dropped)", 0
    masked = min(masked, nodes)
    share = masked / nodes
    # Masked addresses cannot merge landlords, so the portfolios the nodes sit in are the independent groups.
    indep = portfolios if share >= 0.5 or groups is None else groups
    state = "masked" if share >= 0.9 else "unmasked" if share < 0.1 else "partly masked"
    unmasked = nodes - masked
    surnames = f", {officers} officer surnames" if officers is not None else ""
    if status == "existing" or state == "masked":
        if state in ("partly masked", "unmasked") and unmasked >= t.partly_unmasked and status == "existing":
            return ("REVIEW: partly masked",
                    f"{unmasked} of {nodes} nodes at this address are not masked (spelling or ZIP variants missing?)", indep)
        if indep >= t.keep_groups:
            return "KEEP MASKED", f"{indep} independent groups across {nodes} nodes", indep
        return "REVIEW: possibly over-masked", f"only {indep} independent groups among {nodes} nodes{surnames}", indep
    big = officers is not None and officers >= t.auto_surnames
    if nodes >= t.auto_nodes and indep >= t.auto_groups and indep / nodes >= t.auto_ratio and big:
        return "AUTO MASK (strict)", f"{indep} independent groups among {nodes} nodes{surnames}", indep
    if indep <= t.hold_groups or (officers is not None and officers <= t.hold_surnames):
        return "HOLD (one operator?)", f"only {indep} independent groups among {nodes} nodes{surnames}", indep
    return "REVIEW", f"{indep} independent groups among {nodes} nodes{surnames}", indep


# ---------- the run ----------

def _scope(r: Row) -> tuple[bool, str]:
    """How the graph is searched for this row: (True, exact address string) for a suite row, else (False, building prefix)."""
    return (True, r.address.upper().strip()) if r.match == "suite" else (False, graph_prefix(r.address))


def run_triage(existing: list[Row], run_sql: Runner, run_cypher: Runner, *, min_buildings: int = 10,
               min_surnames: int = 20, extras: list[Row] | None = None, thresholds: Thresholds = Thresholds()
               ) -> list[dict[str, Any]]:
    rows = list(existing)
    known = {hpd_key(r.address) for r in rows}
    # Candidates: HPD addresses with many officer surnames that no list row covers. One row per key, the biggest.
    best: dict[str, dict[str, Any]] = {}
    for c in run_sql(HPD_CANDIDATES, {"min_buildings": min_buildings, "min_surnames": min_surnames}):
        if c["key"] in known or c["key"].startswith("|"):
            continue
        if c["key"] not in best or c["buildings"] > best[c["key"]]["buildings"]:
            best[c["key"]] = c
    for c in best.values():
        rows.append(Row("candidate", "HPD scan", f"{c['house']} {c['street']}".strip(), c["zip"], "",
                        f"{min_surnames}+ officer surnames in HPD; not on the list"))
    for e in extras or []:
        if hpd_key(e.address) not in known and hpd_key(e.address) not in best:
            rows.append(e)

    keys = sorted({hpd_key(r.address) for r in rows})
    hpd = {r["key"]: r for r in run_sql(HPD_STATS, {"keys": keys})}
    counts: dict[tuple[bool, str], dict[str, Any]] = {}
    groups: dict[tuple[bool, str], int] = {}
    for exact, count_q, group_q in ((False, GRAPH_COUNTS, GRAPH_GROUPS), (True, GRAPH_COUNTS_EXACT, GRAPH_GROUPS_EXACT)):
        keys_ = sorted({_scope(r)[1] for r in rows if _scope(r)[0] == exact})
        if not keys_:
            continue
        found = {r["p"]: r for r in run_cypher(count_q, {"ps": keys_})}
        counts.update({(exact, p): r for p, r in found.items()})
        unmasked = [p for p, r in found.items() if r["nodes"] and min(r["masked_nodes"], r["nodes"]) / r["nodes"] < 0.5]
        if unmasked:
            groups.update({(exact, r["p"]): r["groups"] for r in run_cypher(group_q, {"ps": unmasked})})

    out: list[dict[str, Any]] = []
    for r in rows:
        h, g = hpd.get(hpd_key(r.address)), counts.get(_scope(r))
        nodes = g["nodes"] if g else 0
        officers = h["officer_surnames"] if h else None
        bucket, why, indep = classify(r.status, nodes, g["portfolios"] if g else 0, g["masked_nodes"] if g else 0,
                                      groups.get(_scope(r)), officers, thresholds)
        out.append({
            "bucket": bucket, "why": why, "status": r.status, "origin": r.origin, "address": r.address, "zip": r.zip,
            "city_state": r.city_state, "note": r.note,
            "graph_nodes": nodes, "graph_names": g["names"] if g else 0, "graph_portfolios": g["portfolios"] if g else 0,
            "masked_nodes": min(g["masked_nodes"], nodes) if g else 0, "independent_groups": indep,
            "hpd_buildings": h["buildings"] if h else "", "officer_surnames": officers if h else "",
            "agent_surnames": h["agent_surnames"] if h else "", "decision": "", "reason": "",
            "match": r.match, "list_kind": r.list_kind, "dos_process_entities": r.dos_process_entities,
            "hpd_agent_registrations": r.hpd_agent_registrations, "basis": r.basis, "review_status": r.review_status,
        })
    out.sort(key=lambda x: (BUCKETS.index(x["bucket"]), -x["graph_nodes"], x["address"]))
    return out


def carry_decisions(rows: list[dict[str, Any]], previous: Path) -> int:
    """Copy decision/reason from an earlier output file (matched on address and ZIP). Returns how many were copied."""
    with previous.open(newline="", encoding="utf-8") as f:
        old = {(r["address"], r["zip"]): (r.get("decision", ""), r.get("reason", "")) for r in csv.DictReader(f)}
    n = 0
    for r in rows:
        d = old.get((r["address"], r["zip"]))
        if d and (d[0] or d[1]):
            r["decision"], r["reason"] = d
            n += 1
    return n


def skip_decided(rows: list[dict[str, Any]], previous: Path, *, open_decisions: tuple[str, ...] = ("", "UNSURE")
                 ) -> tuple[list[dict[str, Any]], int]:
    """Drop rows whose building and ZIP carry a settled decision in an earlier file. UNSURE and blank do not count.

    A building is matched by hpd_key, so '1360 EAST 14TH' and '1360 EAST 14TH STREET' are the same; a blank ZIP matches only a
    blank ZIP. Returns the remaining rows and how many were dropped."""
    with previous.open(newline="", encoding="utf-8") as f:
        settled = {(hpd_key(r["address"]), r["zip"]) for r in csv.DictReader(f)
                   if (r.get("decision") or "").strip().upper() not in open_decisions}
    kept = [r for r in rows if (hpd_key(r["address"]), r["zip"]) not in settled]
    return kept, len(rows) - len(kept)


def write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(COLUMNS))
        w.writeheader()
        w.writerows(rows)
