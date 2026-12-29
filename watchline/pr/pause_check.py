"""The pause_check node: decide whether Bob must answer before the report is written.

Four triggers (specs/rubric-thresholds.md): a verdict within 10 points of a threshold; HDFC + LLC lots that decide the
verdict; a name alias with no shared record; at least 20% of district lots with a latest deed owner outside the
landlord group. `find_pauses` is pure (no input, no database). The terminal prompt, the LangGraph `interrupt()` and the
re-run of earlier nodes belong to the graph assembly; `record_answer` only writes the answer to the ledger as a
human_answer item, so the report can show who decided what.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from watchline.pr.collectors.compute_shares import OUTSIDE_PAUSE_SHARE, Shares
from watchline.pr.collectors.resolve_entities import ResolvedEntities
from watchline.pr.ledger import Ledger, LedgerItem
from watchline.pr.levels import LevelResult, level_of, relied_on
from watchline.pr.research_run import is_archive_copy, is_order_lead, lead_url
from watchline.pr.rubric import CANT_TELL, NETWORK, NETWORK_SHARE, SEVERAL, Verdict

MARGIN_POINTS = 10
MARGIN = "margin"
HDFC_LLC = "hdfc_plus_llc"
ALIAS = "alias"
OUTSIDE = "outside_owners"
FRAGILE = "fragile_level"
LEAD = "unverified_claim"
COURT = "court_order"


@dataclass(frozen=True)
class Choice:
    number: int
    label: str
    changes: str     # what picking it would change, shown under the option
    effect: str      # machine-readable: keep, cant_tell, count_as_network, leave_separate, merge, no_merge, ignore, mention


@dataclass(frozen=True)
class Pause:
    id: str
    trigger: str
    question: str
    evidence: tuple[str, ...]        # ledger ids
    evidence_lines: tuple[str, ...]  # their claims, two or three, for the prompt
    choices: tuple[Choice, ...]
    names: tuple[str, ...] = ()     # the names an alias question is about

    @property
    def key(self) -> str:
        """Identifies the same question across re-runs, so an answered question is not asked twice."""
        return f"{self.trigger}|{'+'.join(self.names)}|{self.question}"


@dataclass(frozen=True)
class Answer:
    pause_id: str
    trigger: str
    choice: Choice
    note: str
    item_id: str


def _items(ledger: Ledger, kind: str, *needles: str, role: str | None = None) -> list[LedgerItem]:
    out = []
    for i in ledger.items:
        if i.kind == kind and (role is None or i.role == role) and all(n.lower() in i.claim.lower() for n in needles):
            out.append(i)
    return out


def _pause(index: int, trigger: str, question: str, items: list[LedgerItem], choices: list[Choice], names=()) -> Pause:
    shown = items[:3]
    return Pause(f"P{index}", trigger, question, tuple(i.id for i in shown), tuple(f"{i.id}: {i.claim}" for i in shown),
                 tuple(choices), tuple(names))


def _hdfc_llc_decides(verdict: Verdict, shares: Shares) -> bool:
    """HDFC + LLC lots decide the verdict when counting them as network owners could change the label, or when they
    sit among the lots that make up the leading owner's share."""
    lots = set(verdict.flags.get(HDFC_LLC, ()))
    if not lots:
        return False
    n = shares.n
    if verdict.label == NETWORK:
        return False   # these lots are not counted in the network share, so counting them could only raise it
    network_lots = n * shares.network_share
    if network_lots + len(lots) >= n * NETWORK_SHARE > network_lots:
        return True                                                                  # counting them would make a network
    leading = {b for s in (shares.entities[:1] + shares.principals[:1]) for b in s.lots}
    return bool(lots & leading)


def single_points(levels: LevelResult) -> list[str]:
    """Texts of the pieces of evidence whose removal would lower the cluster's level."""
    if levels.level >= 5:
        return []
    out: dict[str, str] = {}
    basis = relied_on(levels.core, levels.links)
    for key in {l.key for l in basis if l.level <= levels.level}:
        if level_of(levels.core, [l for l in basis if l.key != key]) > levels.level:
            out[key] = next(l.text for l in basis if l.key == key)
    return [out[k] for k in sorted(out)]


def find_level_pauses(levels: LevelResult, shares: Shares, resolved: ResolvedEntities, ledger: Ledger) -> list[Pause]:
    """Pauses for the five-level scale (specs/rubric-thresholds.md). No margins and no coverage tests: each trigger is
    about the core buildings of one cluster. The receiver-claim trigger waits for a collector that reads non-court sources."""
    pauses: list[Pause] = []
    core = set(levels.core)

    def add(trigger, question, items, choices, names=()):
        pauses.append(_pause(len(pauses) + 1, trigger, question, items, choices, names))

    weak = single_points(levels)
    if weak:
        add(FRAGILE,
            f"The cluster is at level {levels.level} ({levels.label.lower()}), but it rests on {'one link' if len(weak) == 1 else f'{len(weak)} single links'}: "
            + "; ".join(weak[:3]) + ". Without it the level would drop. Report the level as it stands?",
            [ledger.get(i) for i in levels.reasons], [
                Choice(1, "Keep the level", "The report states the level and says it rests on one piece of evidence.", "keep"),
                Choice(2, "Report 'Can't tell' instead", "The report says one link decides the answer and shows it.", "cant_tell"),
            ])

    mixed = [f.bbl for f in shares.flags.get("hdfc_plus_llc", ()) if f.bbl in core]
    if mixed:
        add(HDFC_LLC,
            f"{len(mixed)} core building(s) have an HDFC and an LLC as co-grantees on the latest deed. How should the report describe the owner?",
            _items(ledger, "share", "HDFC together with an LLC"), [
                Choice(1, "Describe the owner as an HDFC partnership", "The report keeps the level and names both grantees.", "keep"),
                Choice(2, "Report 'Can't tell'", "The report says who the owner is cannot be settled from these deeds.", "cant_tell"),
            ])

    for p in resolved.proposals:
        item = _items(ledger, "merge", "Possibly the same", p.names[0])
        if item and not core & set(item[0].lots):
            continue   # an alias among lots outside the cluster does not change its level
        process = [i for i in ledger.items if i.kind == "dos" and set(p.names) <= set(i.entities)]
        add(ALIAS, f"Are {' and '.join(p.names)} the same {p.kind}? ({p.reason}). No shared record confirms it."
            + (" Their DOS filings list the same process agent (a name-match lead)." if process else ""), item + process, [
            Choice(1, "Treat them as one", "Their lots are counted together; the merge is recorded in the appendix.", "merge"),
            Choice(2, "Keep them separate", "Their lots stay separate; the alias is recorded in the appendix.", "no_merge"),
        ], p.names)

    on_links = {l.key.split(":", 1)[1] for l in levels.links if l.key.split(":", 1)[0] in ("person", "manager")}
    for lead in (i for i in ledger.items if is_order_lead(i)):   # research found an order on an official site: Bob decides whether it counts (R5)
        who, url = (lead.entities[0] if lead.entities else "a receiver"), lead_url(lead) or ""
        n = len(levels.core)
        if is_archive_copy(lead):
            what = ("Research found a copy of a court docket, on a site that is not the court's, that appears to show an order naming a receiver or administrator "
                    "(it has not been checked against the court's records): ")
        elif lead.capacity == "receiver":
            what = "Research found a page on an official site that appears to show a court order naming a receiver or administrator: "
        else:
            what = "Research found a court record on an official site that names a party in connection with the owner companies or the operation of these buildings: "
        add(COURT,
            what + f"{lead.claim} ({url}). Read it first. Does it cover {'both buildings' if n == 2 else f'all {n} core buildings'}? "
            "Check its date too: is this still the current arrangement?",
            [lead], [
                Choice(1, f"Yes: count it as a level 2 link for all {n} buildings", "The report adds a level 2 link (one operator) that cites the order or record; it can lift a lower level to 2.", "count_order"),
                Choice(2, "No or not sure: keep it as a lead", "The report lists it under what we couldn't confirm; the level does not change.", "lead_only"),
            ], (who, url))
    for lead in (i for i in ledger.items if i.kind == "lead" and not is_order_lead(i) and on_links & set(i.entities)):
        add(LEAD,
            f"A source that is not a court order or an HPD record says: {lead.claim} ({lead.source.removeprefix('Lead, not verified: ')}). "
            "It cannot raise the level. How should the report treat it?",
            [lead], [
                Choice(1, "Report it as a lead only", "The report lists it under what we couldn't confirm, worded as a lead.", "mention"),
                Choice(2, "Report 'Can't tell'", "The report says a possible receiver or manager has not been verified.", "cant_tell"),
            ], lead.entities)

    if levels.outside:
        add(OUTSIDE,
            f"{len(levels.outside)} of the {len(levels.core)} core buildings have a latest deed owner outside this landlord group. Does that change the picture?",
            _items(ledger, "share", "outside this landlord group"), [
                Choice(1, "Yes: report 'Can't tell'", "The report says a core building belongs to someone else on the latest deed.", "cant_tell"),
                Choice(2, "No: the same owner under another spelling", "The report keeps the level and notes the check.", "ignore"),
                Choice(3, "Keep the level and mention the buildings", "The report keeps the level and lists them.", "mention"),
            ])
    # Court records first: a confirmed one adds a link, and the fragile-level question is asked again on the new analysis only if it still applies.
    pauses.sort(key=lambda p: p.trigger != COURT)
    return [replace(p, id=f"P{i}") for i, p in enumerate(pauses, 1)]


def find_pauses(verdict: Verdict, shares: Shares, resolved: ResolvedEntities, ledger: Ledger,
                levels: LevelResult | None = None) -> list[Pause]:
    if levels is not None:
        return find_level_pauses(levels, shares, resolved, ledger)
    pauses: list[Pause] = []

    def add(trigger, question, items, choices, names=()):
        pauses.append(_pause(len(pauses) + 1, trigger, question, items, choices, names))

    if verdict.margin is not None and verdict.margin <= MARGIN_POINTS:
        support = [ledger.get(i) for i in verdict.reasons]
        add(MARGIN,
            f"The verdict '{verdict.label}' is {verdict.margin:g} points from its threshold. Report it as it stands?",
            support, [
                Choice(1, "Keep the verdict", "The report states the verdict and says it is a close call.", "keep"),
                Choice(2, "Report 'Can't tell' instead", "The report says the evidence is too close to call and shows the numbers.", "cant_tell"),
            ])

    if _hdfc_llc_decides(verdict, shares):
        lots = verdict.flags[HDFC_LLC]
        add(HDFC_LLC,
            f"{len(lots)} district lot(s) have an HDFC and an LLC as co-grantees, and they may decide the verdict. How should they count?",
            _items(ledger, "share", "HDFC together with an LLC"), [
                Choice(1, "Count them with the network (an HDFC partnership)", "The verdict is recomputed with these lots as HDFC owners.", "count_as_network"),
                Choice(2, "List them separately and leave them out", "The verdict is recomputed without them; the report lists them as a flag.", "leave_separate"),
                Choice(3, "Report 'Can't tell'", "The report says these lots could change the answer.", "cant_tell"),
            ])

    for p in resolved.proposals:
        add(ALIAS, f"Are {' and '.join(p.names)} the same {p.kind}? ({p.reason}). No shared record confirms it.",
            _items(ledger, "merge", "Possibly the same", p.names[0]), [
                Choice(1, "Treat them as one", "Their lots are counted together; the merge is recorded in the appendix.", "merge"),
                Choice(2, "Keep them separate", "Their lots stay separate; the alias is recorded in the appendix.", "no_merge"),
            ], p.names)

    if shares.outside_share >= OUTSIDE_PAUSE_SHARE and verdict.label not in (CANT_TELL, SEVERAL):   # those verdicts already account for them
        add(OUTSIDE,
            f"{len(shares.outside)} of the {shares.n} district lots ({round(shares.outside_share * 100)}%) have a latest deed owner outside this landlord group. Does that change the picture?",
            _items(ledger, "share", "outside this landlord group"), [
                Choice(1, "Yes: report 'Can't tell'", "The report says a fifth or more of the district lots belong to others.", "cant_tell"),
                Choice(2, "No: these are the same owners under other spellings", "The report keeps the verdict and notes the check.", "ignore"),
                Choice(3, "Keep the verdict and mention the lots", "The report keeps the verdict and lists the outside lots.", "mention"),
            ])
    return pauses


def record_answer(pause: Pause, number: int, note: str, ledger: Ledger, answered_at: str | None = None) -> Answer:
    choice = next((c for c in pause.choices if c.number == number), None)
    if choice is None:
        raise ValueError(f"pause {pause.id} has no choice {number}")
    return _record(ledger, pause.trigger, choice, note, pause.evidence, answered_at, pause.id)


def stored_answer(pause: Pause, number: int, note: str, answered_at: str | None = None) -> dict:
    """A JSON-friendly record of an answer, kept in the graph state and written to the ledger at the end."""
    choice = next(c for c in pause.choices if c.number == number)
    return {"key": pause.key, "pause_id": pause.id, "trigger": pause.trigger, "number": number, "label": choice.label,
            "effect": choice.effect, "note": note.strip(), "evidence": list(pause.evidence), "names": list(pause.names),
            "answered_at": answered_at}


def restore_answer(rec: dict, ledger: Ledger) -> Answer:
    """Write a stored answer to the ledger. Evidence ids that no longer exist after a re-run are left out."""
    choice = Choice(rec["number"], rec["label"], "", rec["effect"])
    known = {i.id for i in ledger.items}
    return _record(ledger, rec["trigger"], choice, rec["note"], tuple(e for e in rec["evidence"] if e in known),
                   rec.get("answered_at"), rec["pause_id"])


def _record(ledger, trigger, choice, note, evidence, answered_at, pause_id) -> Answer:
    base = [ledger.get(i) for i in evidence]
    lots = tuple(sorted({b for i in base for b in i.lots}))
    in_ad = tuple(sorted({b for i in base for b in i.in_ad}))
    text = f"Reviewer answer to the {trigger.replace('_', ' ')} question: {choice.label}."
    if note.strip():
        text += f" Note: {note.strip()}"
    item = ledger.add(
        kind="human_answer", claim=text, role="context", tier="none", source="Reviewer answer at the terminal",
        query_id="human", lots=lots, in_ad=in_ad, source_date=answered_at, made_by="human", supports=evidence,
    )
    return Answer(pause_id, trigger, choice, note.strip(), item.id)


def apply_answers(verdict: Verdict, answers: list[Answer]) -> Verdict:
    """Apply answers that only change the wording or the label. 'count_as_network', 'leave_separate' and 'merge' need
    the earlier nodes re-run; the graph does that and calls rubric again, so they are left alone here."""
    from dataclasses import replace

    from watchline.pr.rubric import CANT_TELL

    for a in answers:
        if a.choice.effect == "cant_tell" and verdict.label != CANT_TELL:
            verdict = replace(verdict, label=CANT_TELL, level=None, fragile=False,
                              detail=f"A reviewer judged the evidence too uncertain to call. What the records show: {verdict.detail}",
                              notes=verdict.notes + (f"Reviewer answer {a.item_id} changed the verdict to can't tell.",))
        elif a.choice.effect == "keep":
            text = (f"Rests on a single link; kept by the reviewer ({a.item_id})." if a.trigger == FRAGILE
                    else f"Close call; kept by the reviewer ({a.item_id}).")
            verdict = replace(verdict, notes=verdict.notes + (text,))
        elif a.choice.effect == "mention":
            verdict = replace(verdict, notes=verdict.notes + (f"Some lots have owners outside the group; kept by the reviewer ({a.item_id}).",))
    return verdict
