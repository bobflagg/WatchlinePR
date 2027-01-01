"""Write the decisions of the masked-address review back to the list (who-owns-what/portfoliograph/data/masked_addresses.csv).

Input is the review file (triage columns plus decision, reason, evidence, and an optional `approved` column). What each
decision does to the list:

  MASK         adds a row (needs approved=yes); if the address is already listed, it only fills in missing provenance
  UNMASK       removes the row (needs approved=yes)
  KEEP MASKED  the row stays; its provenance is filled in, with review_status `reviewed` when approved=yes, else `checked`
  anything else (UNSURE, DO NOT MASK, blank)  no change

Changes to the mask set (MASK, UNMASK) never happen without approved=yes: a person checks each one. Provenance on every row this
touches: kind (from `list_kind` in the review file, else `unknown` on a new row), sources `masked_review`, snapshot_id
`masked_review-YYYY-MM-DD`, review_status `reviewed` (a person approved it) or `checked` (the pipeline confirmed it, no change).

`plan` only reads; `apply_plan` edits rows in memory; `write_list` keeps the file's columns, order and line endings, so an
unchanged list is written back byte for byte.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

from watchline.pr.masked_triage import graph_prefix


SOURCE = "masked_review"
SEP = "; "
APPROVED = {"yes", "y", "true", "1"}
STATUS_PERSON, STATUS_PIPELINE = "reviewed", "checked"
DONE_STATUSES = (STATUS_PERSON, STATUS_PIPELINE)


@dataclass
class Action:
    kind: str                    # "add", "remove", "fill" (provenance on an existing row) or "skip"
    address: str
    zip: str
    decision: str
    why: str                     # shown in the dry run
    row: dict[str, str] | None = None     # the list row to add, or the row to change or remove
    status: str = ""             # review_status to write on an add or a fill
    kind_hint: str = ""          # `kind` to write when the row has none


@dataclass
class Plan:
    actions: list[Action] = field(default_factory=list)

    def of(self, kind: str) -> list[Action]:
        return [a for a in self.actions if a.kind == kind]


def read_list(path: Path) -> tuple[list[str], list[dict[str, str]], str]:
    """(columns, rows, line ending) of the list file."""
    raw = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in raw else "\n"
    reader = csv.DictReader(io.StringIO(raw, newline=""))
    return list(reader.fieldnames or []), list(reader), newline


def write_list(path: Path, columns: list[str], rows: list[dict[str, str]], newline: str = "\n") -> None:
    out = io.StringIO(newline="")
    w = csv.DictWriter(out, fieldnames=columns, lineterminator=newline, extrasaction="ignore", restval="")
    w.writeheader()
    w.writerows(rows)
    path.write_bytes(out.getvalue().encode("utf-8"))


def identity(r: dict[str, str]) -> tuple[str, str, str, str]:
    return ((r.get("address") or "").strip().upper(), (r.get("zip") or "").strip()[:5], (r.get("city_state") or "").strip().upper(),
            (r.get("match") or "building").strip().lower() or "building")


def _matches(list_rows: list[dict[str, str]], rev: dict[str, str]) -> list[dict[str, str]]:
    """List rows that are the review row: same address, ZIP and city_state, and the same match when the review file has one."""
    a, z, c, m = identity(rev)
    want_match = bool((rev.get("match") or "").strip())
    return [r for r in list_rows if identity(r)[:3] == (a, z, c) and (not want_match or identity(r)[3] == m)]


def _covering(list_rows: list[dict[str, str]], address: str, zip_code: str) -> list[dict[str, str]]:
    """Building rows already on the list for the same building (spelling normalized, ZIP equal or blank on either side)."""
    z = (zip_code or "").strip()[:5]
    return [r for r in list_rows if identity(r)[3] == "building" and graph_prefix(r["address"]) == graph_prefix(address)
            and (not z or not (r.get("zip") or "").strip() or (r.get("zip") or "").strip()[:5] == z)]


def _short(text: str, n: int = 200) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _provenance(row: dict[str, str], *, status: str, date: str, kind: str = "") -> dict[str, str]:
    """The fields to set on a list row; existing values are kept and extended, never replaced (`kind` only when blank)."""
    tag = f"{SOURCE}-{date}"
    sources, snap = (row.get("sources") or "").strip(), (row.get("snapshot_id") or "").strip()
    return {
        "kind": (row.get("kind") or "").strip() or kind,
        "sources": sources if SOURCE in sources.split(SEP) else (f"{sources}{SEP}{SOURCE}" if sources else SOURCE),
        "snapshot_id": snap if tag in snap.split(SEP) else (f"{snap}{SEP}{tag}" if snap else tag),
        "review_status": status,
    }


def _recorded(row: dict[str, str], status: str) -> bool:
    """True when this row already carries the provenance this decision would write (so a second run changes nothing)."""
    cur = (row.get("review_status") or "").strip()
    return SOURCE in (row.get("sources") or "").split(SEP) and (cur == STATUS_PERSON or cur == status)


def plan(list_rows: list[dict[str, str]], reviewed: list[dict[str, str]], *, date: str,
         seed: list[dict[str, str]] | None = None) -> Plan:
    """`seed` is an optional staging list (same columns). A new row starts as a copy of its seed row, so the DOS count, basis,
    sources and snapshot that the staging run recorded are kept and `masked_review` is added to them."""
    out = Plan()
    seeds = {identity(r): r for r in seed or []}
    seen: set[tuple[str, str, str, str]] = set()
    for rev in reviewed:
        decision = (rev.get("decision") or "").strip().upper()
        addr, zip_code = rev.get("address", ""), rev.get("zip", "")
        if decision not in ("MASK", "UNMASK", "KEEP MASKED"):
            continue
        key = identity(rev) + (decision,)
        if key in seen:
            continue
        seen.add(key)
        approved = (rev.get("approved") or "").strip().lower() in APPROVED
        found = _matches(list_rows, rev)
        skip = lambda why: out.actions.append(Action("skip", addr, zip_code, decision, why))   # noqa: E731
        if len(found) > 1:
            skip("more than one list row matches; re-run the triage so the review file carries `match`")
            continue
        row = found[0] if found else None
        status = STATUS_PERSON if approved else STATUS_PIPELINE
        if decision == "MASK":
            if not approved:
                skip("a MASK needs approved=yes")
            elif row is None and (rev.get("match") or "building").strip() != "suite" and (cover := _covering(list_rows, addr, zip_code)):
                skip(f"the building is already covered by list row {cover[0]['address']} {cover[0].get('zip', '')}".rstrip())
            elif row is None:
                new = {c: "" for c in ("address", "zip", "city_state", "match", "kind", "note", "basis", "dos_process_entities",
                                       "hpd_agent_registrations", "sources", "snapshot_id", "review_status")}
                new.update({k: v for k, v in (seeds.get(identity(rev)) or {}).items() if k in new})
                evidence = _short(rev.get("evidence", ""), 300)
                new.update(address=" ".join(addr.upper().split()), zip=(zip_code or "").strip()[:5], city_state=(rev.get("city_state") or "").strip(),
                           match=(rev.get("match") or new["match"] or "building").strip() or "building", note=_short(rev.get("reason", "")),
                           kind=(rev.get("list_kind") or new["kind"] or "unknown"))
                if evidence:
                    new["basis"] = f"{new['basis']}; evidence: {evidence}" if new["basis"] else evidence
                new.update(_provenance(new, status=status, date=date, kind=new["kind"]))
                out.actions.append(Action("add", addr, zip_code, decision, "new row", new, status))
            elif _recorded(row, status):
                skip("already on the list with this provenance")
            else:
                out.actions.append(Action("fill", addr, zip_code, decision, "already listed; provenance filled in", row, status,
                                          rev.get("list_kind") or ""))
        elif decision == "UNMASK":
            if not approved:
                skip("an UNMASK needs approved=yes")
            elif row is None:
                skip("not on the list (already removed?)")
            else:
                out.actions.append(Action("remove", addr, zip_code, decision, "row removed", row))
        else:   # KEEP MASKED
            if row is None:
                skip("not on the list; nothing to record")
            elif _recorded(row, status):
                skip("already recorded")
            else:
                out.actions.append(Action("fill", addr, zip_code, decision, f"stays masked; review_status {status}", row, status,
                                          rev.get("list_kind") or ""))
    return out


def apply_plan(list_rows: list[dict[str, str]], p: Plan, *, date: str) -> list[dict[str, str]]:
    """The list after the plan, as a new list; the rows in `list_rows` are not changed."""
    by_id = {id(a.row): a for a in p.actions if a.row is not None and a.kind in ("remove", "fill")}
    out: list[dict[str, str]] = []
    for r in list_rows:
        a = by_id.get(id(r))
        if a is None:
            out.append(dict(r))
        elif a.kind == "fill":
            fresh = dict(r)
            fresh.update(_provenance(r, status=a.status, date=date, kind=a.kind_hint))
            out.append(fresh)
    out.extend(dict(a.row) for a in p.actions if a.kind == "add" and a.row is not None)
    return out


def describe(p: Plan) -> list[str]:
    lines = []
    for kind, label in (("add", "ADD"), ("remove", "REMOVE"), ("fill", "RECORD"), ("skip", "skip")):
        for a in p.of(kind):
            lines.append(f"{label:<7}{a.decision:<12}{a.address} {a.zip}  — {a.why}".rstrip())
    return lines
