"""Plain facts for the report, built from the analysis with no LLM: the building table, the link map, the "what we
couldn't confirm" sentences, the confidence label and the appendix lists. Facts that exist only in the run's summary
(for example "3 district lots have no deed") are added to the ledger as context items, so every sentence of the
report cites a ledger item.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, replace

from watchline.pr import queries
from watchline.pr.report_verify import BANNED
from watchline.pr.analysis import Analysis
from watchline.pr.ledger import Ledger
from watchline.pr.names import nice_case
from watchline.pr.owner_types import TYPE_NAMES
from watchline.pr.rubric import CANT_TELL, SEVERAL, Verdict

SUMMARY_SOURCE = "Summary of this review's own checks (see the cited evidence)"
MAP_PEOPLE, MAP_ENTITIES, MAP_AGENTS = 6, 12, 6
CHECK_SUFFIX = {"none_found": "no result in the records checked", "not_in_data": "not in our data",
                "failed": "the check failed, so this is unknown", "not_checked": "not checked"}


def confidence(verdict: Verdict) -> str:
    if verdict.level is not None:
        if verdict.label == CANT_TELL:
            return "Not enough to judge"
        return "Rests on a single link" if verdict.fragile else ("Nothing found" if verdict.level == 5 else "Supported by more than one link")
    if verdict.label == CANT_TELL:
        return "Not enough to judge"
    if verdict.margin is None:
        return f"Based on only {verdict.district_lots} building{'s' if verdict.district_lots != 1 else ''} in the district"
    if verdict.margin <= 10:
        return "Close call"
    return "Clear margin" if verdict.margin >= 20 else "Moderate margin"


@dataclass(frozen=True)
class BuildingRow:
    address: str
    units: int
    owner: str
    owner_date: str        # date recorded
    signed: str            # date signed, when ACRIS has it
    owner_type: str
    hpd_owner: str


def building_rows(a: Analysis, which: str = "all") -> list[BuildingRow]:
    """which: "all" district buildings, "core" (the cluster's buildings) or "context" (the other district buildings)."""
    lots = {l.bbl: l for l in a.portfolio.lots}
    core = set(a.levels.core) if a.levels else set()
    rows = []
    for bbl in sorted(a.scope.in_ad, key=lambda b: (lots[b].address, b)):
        if (which == "core" and bbl not in core) or (which == "context" and bbl in core):
            continue
        latest = a.deeds.latest[bbl]
        rows.append(BuildingRow(
            nice_case(lots[bbl].address), lots[bbl].units or 0,
            "; ".join(nice_case(o) for o in latest.owners) if latest.owners else "No deed on record", latest.recorded or "",
            a.doc_dates.get(latest.document_id or "", ""),
            TYPE_NAMES.get(latest.owner_type, latest.owner_type), "; ".join(nice_case(o) for o in a.hpd.owner_companies.get(bbl, ())),
        ))
    return rows


def cluster_view(a: Analysis) -> Analysis:
    """The analysis with shares and deed groups cut down to the cluster's core buildings (for the link map)."""
    if not a.levels:
        return a
    core = set(a.levels.core)

    def cut(shares):
        out = []
        for s in shares:
            lots = tuple(b for b in s.lots if b in core)
            if lots:
                out.append(replace(s, lots=lots, count=len(lots), share=len(lots) / len(core)))
        return tuple(sorted(out, key=lambda s: (-s.count, s.name)))

    sh = a.shares
    shares = replace(sh, district_lots=tuple(b for b in sh.district_lots if b in core), entities=cut(sh.entities),
                     principals=cut(sh.principals), agent_offices=cut(sh.agent_offices), agents=cut(sh.agents))
    groups = tuple(replace(g, lots=tuple(b for b in g.lots if b in core)) for g in a.deed_groups.groups if core & set(g.lots))
    return replace(a, shares=shares, deed_groups=replace(a.deed_groups, groups=groups))


def scope_sentence(a: Analysis) -> str:
    total, n = len(a.portfolio.lots), len(a.scope.in_ad)
    text = f"{n} of the {total} buildings in this portfolio are in Assembly District {a.scope.ad}."
    if a.levels:
        text += (f" This review is about {len(a.levels.core)} of them, one cluster of nearby buildings; "
                 f"the other {n - len(a.levels.core)} district buildings are shown as context.")
    if a.scope.unknown:
        text += f" {len(a.scope.unknown)} could not be placed in a district."
    return text


def flagged_lots(a: Analysis) -> dict[str, list[BuildingRow]]:
    """Lots with an LLC, or an HDFC with an LLC, as latest deed owner, listed separately."""
    wanted = {r.address: r for r in building_rows(a)}
    lots = {l.bbl: nice_case(l.address) for l in a.portfolio.lots}
    return {kind: [wanted[lots[b]] for b in bbls if lots[b] in wanted] for kind, bbls in a.verdict.flags.items()}


def _context(ledger: Ledger, claim: str, lots=(), in_ad=()) -> str:
    return ledger.add(kind="context", claim=claim, role="context", tier="none", source=SUMMARY_SOURCE,
                      query_id="derived", lots=tuple(lots), in_ad=tuple(in_ad)).id


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def couldnt_confirm(a: Analysis, ledger: Ledger) -> list[dict]:
    """The "what we couldn't confirm" box: plain sentences, each citing a ledger item. Never empty."""
    out: list[dict] = []
    district = set(a.scope.in_ad)

    def add(text: str, lots=(), in_ad=()):
        out.append({"id": f"C{len(out) + 1}", "section": "unconfirmed", "text": text, "origin": "template",
                    "cites": [_context(ledger, text, lots, in_ad)]})

    if a.prov.unexplained:
        kinds = " and ".join(f"{n} {k.replace('CONNECTED_BY_', '').lower()}" for k, n in sorted(a.prov.unexplained.items()))
        add(f"The grouping joins some landlord records with name-matching ({kinds} links), and the data do not say why, so we did not use them as evidence.")
    if a.prov.builds_differ:
        add("The tables that explain why records were linked come from different builds, so some links may not match the graph. Treat the link evidence with caution.")
    managed = sorted({(l.references[0], l.basis) for l in a.prov.links if l.kind == "company" and l.basis in ("agent", "mixed")})
    if managed:
        names = ", ".join(nice_case(c) for c, _ in managed[:3]) + (" and more" if len(managed) > 3 else "")
        n = sum(1 for l in a.prov.links if l.kind == "company" and l.basis in ("agent", "mixed"))
        add(f"The grouping also joins {_plural(n, 'pair', 'pairs')} of landlord records through a shared management company ({names}). "
            "That shows shared management, not ownership, so we did not use it as evidence of ownership.")
    if a.prov.unchecked:
        one = len(a.prov.unchecked) == 1
        add(f"{_plural(len(a.prov.unchecked), 'deed or curated link has', 'deed or curated links have')} no matching record in the build tables, so we did not rely on {'it' if one else 'them'}.")
    for item in ledger.items:   # leads from sources that are not a court order or an HPD record
        if item.kind == "lead":
            docket = "a court record archive" in item.source
            line = item.claim
            if "\u201c" in line and BANNED.search(line.split("\u201c", 1)[1]):   # the quoted words may not appear in the report; the page still has them
                line = line.split("\u201c", 1)[0].rstrip(": ") + " (the passage is on the cited page)"
            add(f"{'A lead from a copy of a court docket, not checked against the court' + chr(39) + 's records' if docket else 'A lead, not verified in a court order or an HPD record'}: "
                f"{line.rstrip('.')} ({item.source.removeprefix('Lead, not verified: ')}).", item.lots, item.in_ad)
    leads = [i for i in ledger.items if i.kind == "dos" and any(t in i.claim for t in ("share the name", "same process agent", "were all filed on"))]
    leads.sort(key=lambda i: 0 if "were all filed on" in i.claim else 1 if "at the same address" in i.claim else 2)   # strongest hint first
    for item in leads:   # DOS name matches that are ambiguous, share a process agent or were filed together
        if True:
            add(item.claim.replace("we did not pick one.", "we did not pick one, so none is used."), item.lots, item.in_ad)
    for item in ledger.items:   # checks, each worded by what came back
        if item.kind == "check" and item.outcome in CHECK_SUFFIX and not item.claim.startswith("No deed found"):
            add(f"{item.claim.rstrip('.')} ({CHECK_SUFFIX[item.outcome]}).", item.lots, item.in_ad)
    no_deed = [b for b in (a.levels.core if a.levels else a.scope.in_ad) if a.deeds.latest[b].owner_type == "no_deed"]
    if no_deed:
        add(f"{_plural(len(no_deed), 'building in the district has', 'buildings in the district have')} no deed on record, so its owner is not confirmed.", no_deed, no_deed)
    outside_lots = [f for f in a.shares.outside if not a.levels or f.bbl in a.levels.core]
    if outside_lots:
        lots = [f.bbl for f in outside_lots]
        names = {l.bbl: nice_case(l.address) for l in a.portfolio.lots}
        shown = "; ".join(
            f"{names[f.bbl]} (deed to {' and '.join(nice_case(o) for o in f.owners)}, recorded {a.deeds.latest[f.bbl].recorded or 'date unknown'})"
            for f in outside_lots[:5]) + (f"; and {len(lots) - 5} more" if len(lots) > 5 else "")
        add(f"{_plural(len(lots), 'building has', 'buildings have')} a latest deed owner that differs from the owner HPD lists, so ownership may have changed: {shown}.", lots, lots)
    if a.shares.outside_unchecked:
        lots = list(a.shares.outside_unchecked)
        add(f"{_plural(len(lots), 'building has', 'buildings have')} a deed but no HPD owner company to compare it with.", lots, lots)
    names = sorted(set(a.deeds.unreviewed) | set(a.deeds.inferred_hdfc))
    if a.levels:
        held = {nice for b in a.levels.core for nice in a.deeds.latest[b].owners}
        names = [n for n in names if n in held or nice_case(n) in {nice_case(h) for h in held}]
    if names:
        add(f"{_plural(len(names), 'owner name has', 'owner names have')} not been checked by a person, so {'its owner type is' if len(names) == 1 else 'their owner types are'} a guess from the name.")
    if a.hubs.hubs:
        add(f"{_plural(len(a.hubs.hubs), 'address is', 'addresses are')} shared by many different landlords, so we did not count {'it' if len(a.hubs.hubs) == 1 else 'them'} as a link.")
    proposals = a.resolved.proposals
    if a.levels:   # only pairs that touch a core building
        near = {p.names: {b for i in ledger.items if i.kind == "merge" and p.names[0] in i.claim for b in i.lots} for p in proposals}
        proposals = tuple(p for p in proposals if set(a.levels.core) & near[p.names])
    if proposals:
        add(f"{_plural(len(proposals), 'pair of names', 'pairs of names')} might be the same person or company, but no record confirms it, so they were left separate.")
    if a.verdict.label == SEVERAL and a.shares.principals:
        who = a.shares.principals[0].name
        m = next((re.search(r"head officer for (\d+) owner companies covering (\d+) lots", i.claim) for i in ledger.items
                  if i.kind == "hpd_role" and i.claim.startswith(f"HPD lists {who} as head officer") and
                  re.search(r"head officer for (\d+) owner companies covering (\d+) lots", i.claim)), None)
        if m:
            add(f"HPD lists {nice_case(who)} as head officer for {m.group(1)} owner companies across {m.group(2)} lots, more than one owner usually runs. "
                "This may be a manager or court-appointed receiver, which we cannot tell from these records.")
    for note in a.verdict.notes:
        add(note)
    outside = len(a.portfolio.lots) - len(district) - len(a.scope.unknown)
    if outside > 0:
        add(f"{_plural(outside, 'building', 'buildings')} of this portfolio lie outside Assembly District {a.scope.ad} and did not count toward the {'level' if a.verdict.level else 'verdict'}.")
    add("Deeds can lag a sale that has not been recorded yet, and registrations can be out of date, so owners shown here are as of the dates in the appendix.")
    return out


def queries_used(ledger: Ledger) -> list[tuple[str, str]]:
    known = {q.id: q.text.strip() for q in vars(queries).values() if isinstance(q, queries.Query)}
    return [(qid, known[qid]) for qid in sorted({i.query_id for i in ledger.items}) if qid in known]


def data_dates(ledger: Ledger) -> dict[str, tuple[str, str]]:
    """Earliest and latest record date per kind of source."""
    by: dict[str, list[str]] = {}
    for i in ledger.items:
        if i.source_date and i.kind in ("deed", "hpd_role", "acris_link", "litigation"):
            by.setdefault({"deed": "Deeds (ACRIS)", "hpd_role": "HPD registrations", "acris_link": "Loans and agreements (ACRIS)", "litigation": "HPD litigation"}[i.kind], []).append(i.source_date)
    return {k: (min(v), max(v)) for k, v in sorted(by.items())}


@dataclass(frozen=True)
class MapNode:
    label: str
    full: str
    kind: str
    x: int
    y: int


def _group_owner(g) -> str:
    first = nice_case(g.owners[0]) if g.owners else "unknown owner"
    rest = len(g.owners) - 1
    return f"latest deeds to {first}" if rest <= 0 else f"latest deeds to {first} and {rest} other owner{'s' if rest > 1 else ''}"


def link_map_svg(a: Analysis) -> str:
    """People (head officers or individual owners), owner entities and agents in the district, joined where they share a lot."""
    sh = a.shares
    core = set(a.levels.core) if a.levels else set()

    def touches(share) -> bool:
        return bool(core & set(share.lots))

    def first(shares, limit):   # boxes that touch the cluster come first, so the cap never hides them
        return tuple(sorted(shares, key=lambda s: not touches(s))[:limit]) if core else tuple(shares[:limit])

    people, entities, agents = first(sh.principals, MAP_PEOPLE), first(sh.entities, MAP_ENTITIES), first(sh.agents, MAP_AGENTS)
    colors = {"hdfc": "#0f766e", "nonprofit": "#1d4ed8", "public": "#52525b", "llc": "#b45309", "hdfc_plus_llc": "#9d174d",
              "company": "#7c3aed", "individual": "#7c3aed", "unknown": "#52525b"}
    # Color owner boxes by deed group when the deeds split the district lots into two or more groups.
    group_of: dict[str, int] = {}
    groups = a.deed_groups.groups
    shades = [("#0f766e", "#ccfbf1"), ("#b45309", "#fef3c7"), ("#1d4ed8", "#dbeafe"), ("#9d174d", "#fce7f3")]
    if len(groups) >= 2:
        lot_group = {b: min(i, len(shades)) for i, g in enumerate(groups) for b in g.lots}
        for e in entities:
            votes = [lot_group[b] for b in e.lots if b in lot_group]
            if votes:
                group_of[e.name] = max(set(votes), key=votes.count)
        entities = sorted(entities, key=lambda e: group_of.get(e.name, 99))
    # Order agents and people by where the owner boxes they connect to sit, so their lines run short and rarely cross.
    def centre(share) -> float:
        hits = [i for i, e in enumerate(entities) if set(e.lots) & set(share.lots)]
        return sum(hits) / len(hits) if hits else len(entities)

    agents = sorted(agents, key=lambda g: (centre(g), g.name))
    people = sorted(people, key=lambda q: (centre(q), q.name))
    cols = {"people": 10, "entities": 255, "agents": 500}
    width, box_w, box_h = 730, 220, 34
    AGENT_STEP = 76      # least distance between agent boxes (a box is 34 tall), so their lines can be told apart

    def y(i: int) -> int:
        return 50 + i * 44

    pos_p = {s.name: y(i) for i, s in enumerate(people)}
    pos_e = {s.name: y(i) for i, s in enumerate(entities)}
    # Each agent sits level with the owner boxes it serves, pushed down as far as needed to keep AGENT_STEP between boxes.
    pos_a: dict[str, int] = {}
    floor = 50
    for g in agents:
        served = [pos_e[e.name] for e in entities if set(e.lots) & set(g.lots)]
        want = round(sum(served) / len(served)) if served else floor
        pos_a[g.name] = floor = max(want, floor)
        floor += AGENT_STEP
    bottom = max([y(len(entities) - 1), y(len(people) - 1), *(pos_a.values() or [50])]) + box_h
    height = bottom + 30 + (18 * min(len(groups), len(shades) + 1) if group_of else 0) + 10
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-labelledby="mapTitle" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto">',
             "<style>svg:has(.ent:hover) .ent:not(:hover) path{stroke-opacity:.1}.ent:hover path{stroke-opacity:1;stroke-width:3}</style>",
             '<title id="mapTitle">Link map: people, owner companies and agents in the district, joined where they share a building</title>']
    for head, key in (("Head officer or individual owner", "people"), ("Owner on record", "entities"), ("Registered agent", "agents")):
        parts.append(f'<text x="{cols[key]}" y="26" font-size="13" font-weight="700" fill="#111">{html.escape(head)}</text>')
    def box(col: str, yy: int, share, color: str, tag: str, fill: str = "#fff") -> None:
        label = share.name if len(share.name) <= 30 else share.name[:29] + "…"
        label_w = sum(0.68 if c.isupper() else 0.55 for c in label) * 11.5      # a line of capitals is wider than the box looks
        label_fit = f' textLength="{box_w - 16}" lengthAdjust="spacingAndGlyphs"' if label_w > box_w - 16 else ""
        hit = len(core & set(share.lots))
        extra = f" ({hit} in cluster)" if core and hit else ""
        line2 = f"{tag}: {share.count} of {sh.n}{extra}".replace("deed group", "group")
        fit = box_w - 16
        squeeze = f' textLength="{fit}" lengthAdjust="spacingAndGlyphs"' if len(line2) * 10.5 * 0.55 > fit else ""   # keep the line inside the box
        heavy = (4, 1) if hit else (2, 0.45) if core else (2, 1)
        parts.append(f'<g opacity="{heavy[1] if heavy[1] < 1 else 1}"><title>{html.escape(share.name)}: {share.count} of {sh.n} buildings{extra}</title>'
                     f'<rect x="{cols[col]}" y="{yy}" width="{box_w}" height="{box_h}" rx="5" fill="{fill}" stroke="{color}" stroke-width="{heavy[0]}"/>'
                     f'<text x="{cols[col] + 8}" y="{yy + 15}" font-size="11.5" fill="#111"{label_fit}>{html.escape(label)}</text>'
                     f'<text x="{cols[col] + 8}" y="{yy + 29}" font-size="10.5" fill="#444"{squeeze}>{html.escape(line2)}</text></g>')

    def curve(x1: int, y1: int, x2: int, y2: int, color: str, strong: bool = True) -> str:
        mid = (x1 + x2) // 2
        return (f'<path d="M{x1},{y1} C{mid},{y1} {mid},{y2} {x2},{y2}" fill="none" stroke="{color}" stroke-width="{1.6 if strong else 1}" '
                f'stroke-opacity="{0.75 if strong else 0.25}"/>')

    for s in people:
        box("people", pos_p[s.name], s, "#52525b", "buildings")
    for s in entities:
        kind = TYPE_NAMES.get(sh.entity_types.get(s.name, ""), "owner")
        if s.name in group_of:
            n = group_of[s.name]
            stroke, fill = shades[min(n, len(shades) - 1)]
            tag, bfill = f"{kind}, deed group {n + 1}", fill
        else:
            stroke, tag, bfill = colors.get(sh.entity_types.get(s.name, ""), "#52525b"), kind, "#fff"
        cy = pos_e[s.name] + box_h // 2
        parts.append("<g class='ent'>")
        for p in people:
            if set(p.lots) & set(s.lots):
                parts.append(curve(cols["people"] + box_w, pos_p[p.name] + box_h // 2, cols["entities"], cy, stroke, not core or (touches(p) and touches(s))))
        for g in agents:
            if set(s.lots) & set(g.lots):
                parts.append(curve(cols["entities"] + box_w, cy, cols["agents"], pos_a[g.name] + box_h // 2, stroke, not core or (touches(g) and touches(s))))
        box("entities", pos_e[s.name], s, stroke, tag, bfill)
        parts.append("</g>")
    for s in agents:
        box("agents", pos_a[s.name], s, "#52525b", "buildings")
    more = [(len(sh.principals) - len(people), "people", cols["people"]), (len(sh.entities) - len(entities), "owners", cols["entities"]),
            (len(sh.agents) - len(agents), "agents", cols["agents"])]
    for n, word, x in more:
        if n > 0:
            parts.append(f'<text x="{x}" y="{height - 10}" font-size="11.5" fill="#444">+ {n} more {word}</text>')
    if group_of:
        ly = height - 18 * min(len(groups), len(shades) + 1) - 2
        for i, g in enumerate(groups[:len(shades)]):
            stroke, fill = shades[i]
            parts.append(f'<rect x="{cols["entities"]}" y="{ly + 18 * i}" width="12" height="12" rx="2" fill="{fill}" stroke="{stroke}" stroke-width="2"/>'
                         f'<text x="{cols["entities"] + 18}" y="{ly + 18 * i + 10}" font-size="11.5" fill="#444">Deed group {i + 1}: {len(g.lots)} of {sh.n} buildings, {html.escape(_group_owner(g))}</text>')
    parts.append("</svg>")
    return "".join(parts)
