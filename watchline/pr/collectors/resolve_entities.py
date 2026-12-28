"""Collector: decide which spellings of a person or company name are the same (no database, no LLM).

Rules (Bob, Cases 4 and 5; see the coherence-rubric skill):
  * Automatic merge: the names differ only by spelling, AND HPD lists a business address they share (a shared
    postal-address hub does not count). Companies also need a shared officer on an HPD registration, and may differ
    by a loose pattern ("2180 W LLC" and "2180 WALTON LLC").
  * A loose company pair also merges when both names appear on deeds of the same lot recorded on the same day
    (Case 5: "2180 WALTON LLC" conveyed the lot to "2180 W LLC" the day it bought it). Bob, 2026-12-22.
  * Otherwise the pair is only proposed, never merged. Nothing here is a finding about ownership.
Every merge and every proposal is a ledger item so the report appendix can list it.
Names typed HDFC, nonprofit, public or lender are not merged here: their identity comes from the HPD owner of the lot.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import re
from itertools import combinations

from watchline.pr import queries
from watchline.pr.collectors.address_hubs import AddressFindings
from watchline.pr.collectors.deeds import DeedFindings
from watchline.pr.collectors.hpd_roles import HpdFindings
from watchline.pr.collectors.load_portfolio import Portfolio
from watchline.pr.collectors.scope_ad import Scope
from watchline.pr.ledger import Ledger
from watchline.pr.names import address_key, normalize_name
from watchline.pr.owner_types import classify

PERSON_LAST_NAME_RATIO = 0.8
MANAGER_NAME_RATIO = 0.9     # two manager company names this alike, at one business address, are one manager
_MANAGER_WORDS = {"MGMT": "MANAGEMENT", "MGT": "MANAGEMENT", "PROP": "PROPERTY", "PROPS": "PROPERTIES", "RLTY": "REALTY"}
COMPANY_SUFFIXES = {"LLC", "LP", "CORP", "CO", "INC", "LTD"}
_STREET_WORDS = {"AVE": "AVENUE", "ST": "STREET", "BLVD": "BOULEVARD", "RD": "ROAD", "PL": "PLACE", "DR": "DRIVE",
                 "TER": "TERRACE", "PKWY": "PARKWAY", "CT": "COURT"}
_FORMS = {"CORPORATION": "CORP", "COMPANY": "CO", "INCORPORATED": "INC"}
_ROMAN = re.compile(r"^[IVX]+$")


@dataclass(frozen=True)
class Merge:
    names: tuple[str, ...]
    canonical: str
    kind: str                 # "person" or "company"
    reason: str
    source: str | None = None   # None: HPD registration ids of the names


@dataclass(frozen=True)
class Proposal:
    names: tuple[str, ...]
    kind: str
    reason: str


@dataclass(frozen=True)
class ResolvedEntities:
    canonical: dict[str, str]          # every name seen -> its canonical name (itself when not merged)
    merges: tuple[Merge, ...]
    proposals: tuple[Proposal, ...]


def similar_people(a: str, b: str) -> bool:
    """Same first name, same number of words, last names that differ only slightly (Benhammou / Benhammov)."""
    ta, tb = a.split(), b.split()
    if a == b or len(ta) != len(tb) or not 2 <= len(ta) <= 3 or ta[:-1] != tb[:-1]:
        return False
    return SequenceMatcher(None, ta[-1], tb[-1]).ratio() >= PERSON_LAST_NAME_RATIO


def _tokens(name: str) -> list[str]:
    """Words with legal-form spellings unified ('L L C' -> LLC, CORPORATION -> CORP) and street words spelled out."""
    text = re.sub(r"\bL L C\b", "LLC", re.sub(r"\bL P\b", "LP", name))
    return [_STREET_WORDS.get(_FORMS.get(t, t), _FORMS.get(t, t)) for t in text.split()]


def _split(tokens: list[str]) -> tuple[list[str], tuple[str, ...]]:
    i = len(tokens)
    while i > 0 and tokens[i - 1] in COMPANY_SUFFIXES:
        i -= 1
    return tokens[:i], tuple(tokens[i:])


def _numeric(token: str) -> bool:
    return any(c.isdigit() for c in token) or bool(_ROMAN.match(token))


def _words_match(x: str, y: str) -> bool:
    """Equal; or, for ordinary words only, one a prefix of the other ('W', 'WALTON') or a near-spelling.
    Numbers and roman numerals must match exactly: 'APARTMENT I' and 'APARTMENT II' are different companies."""
    if x == y:
        return True
    if _numeric(x) or _numeric(y):
        return False
    return x.startswith(y) or y.startswith(x) or SequenceMatcher(None, x, y).ratio() >= 0.9


def similar_companies(a: str, b: str) -> bool:
    """Two company names for one company: only spelling, abbreviation or a missing lone letter differs, and the legal
    form (LLC, CORP, INC, ...) is the same. 'Associates' and 'Associates LLC' are not the same."""
    if a == b:
        return False
    ta, tb = _tokens(a), _tokens(b)
    if ta == tb:
        return True
    (body_a, form_a), (body_b, form_b) = _split(ta), _split(tb)
    if form_a != form_b or not body_a or not body_b:
        return False
    if len(body_a) == len(body_b):
        return all(_words_match(x, y) for x, y in zip(body_a, body_b))
    longer, shorter = (body_a, body_b) if len(body_a) > len(body_b) else (body_b, body_a)
    if len(longer) - len(shorter) != 1:
        return False
    return any(
        len(t) == 1 and t.isalpha() and not _ROMAN.match(t) and longer[:i] + longer[i + 1:] == shorter
        for i, t in enumerate(longer)
    )


def similar_managers(a: str, b: str) -> bool:
    """Two managing-agent company names that differ in spelling, a typo or a legal-form abbreviation. Used only with a shared
    business address. Names with a number in them (building companies) never match loosely."""
    key = lambda n: " ".join(_MANAGER_WORDS.get(t, t) for t in _tokens(n))  # noqa: E731
    numbers = lambda n: [t for t in _tokens(n) if _numeric(t)]  # noqa: E731
    if a == b or numbers(a) != numbers(b) or any(c.isdigit() for c in a + b):
        return False
    return SequenceMatcher(None, key(a), key(b)).ratio() >= MANAGER_NAME_RATIO


def abbreviation_key(name: str) -> str:
    """The name with legal forms and street words spelled one way: 'SERVIAM GARDENS ASSOCIATES L P' matches '... LP',
    and '1699 TOPPING AVE LLC' matches '1699 TOPPING AVENUE LLC'."""
    return " ".join(_tokens(name))


def _kind(name: str) -> str | None:
    t = classify(name)
    return "person" if t == "individual" else "company" if t in {"llc", "company"} else None


def resolve_entities(
    portfolio: Portfolio, scope: Scope, deeds: DeedFindings, hpd: HpdFindings, hubs: AddressFindings, ledger: Ledger
) -> ResolvedEntities:
    in_ad = set(scope.in_ad)
    lots_of: dict[str, set[str]] = {}

    def add(name: str, bbls) -> None:
        if name:
            lots_of.setdefault(name, set()).update(bbls)

    for node in portfolio.landlords:
        add(normalize_name(node.name), node.bbls)
    for person, bbls in hpd.owner_side.items():
        add(person, bbls)
    for bbl, names in hpd.owner_companies.items():
        for name in names:
            add(name, [bbl])
    for bbl, latest in deeds.latest.items():
        for name in latest.owners:
            add(normalize_name(name), [bbl])
    for (bbl, _day), names in deeds.same_day.items():       # earlier holders matter for the same-day rule
        for name in names:
            if _kind(name) == "company":
                add(name, [bbl])

    current = set(lots_of) - {n for names in deeds.same_day.values() for n in names} | {
        normalize_name(n) for latest in deeds.latest.values() for n in latest.owners}
    hub_keys = {address_key(h) for h in hubs.hubs}
    parent = {n: n for n in lots_of}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    merges_by_pair: list[tuple[str, str, str, str, str | None]] = []   # (a, b, kind, reason, source) automatic merges
    proposals: list[Proposal] = []
    for kind, similar in (("person", similar_people), ("company", similar_companies)):
        names = sorted(n for n in lots_of if _kind(n) == kind)
        for a, b in combinations(names, 2):
            if not similar(a, b) or not (a in current or b in current):
                continue   # two historical names that nobody holds now are not worth a note
            if kind == "company" and abbreviation_key(a) == abbreviation_key(b) and lots_of[a] & lots_of[b]:
                merges_by_pair.append((a, b, kind, "the names differ only in a company suffix or street-type abbreviation "
                                                    "and both name the same lot", "Names on the same lot (ACRIS deeds, HPD registrations)"))
                parent[find(b)] = find(a)
                continue
            day = next((d for (bbl, d), names in sorted(deeds.same_day.items()) if a in names and b in names), None)
            if kind == "company" and day:
                merges_by_pair.append((a, b, kind, f"the names are similar and both appear on deeds of the same lot recorded "
                                                    f"on {day}, so they are counted as one owner", "ACRIS deed documents recorded on the same day"))
                parent[find(b)] = find(a)
                continue
            keys_a = {address_key(x) for x in hpd.addresses.get(a, ())}
            keys_b = {address_key(x) for x in hpd.addresses.get(b, ())}
            shared = keys_a & keys_b
            usable = shared - hub_keys
            if not keys_a or not keys_b:
                proposals.append(Proposal((a, b), kind, "HPD has no business address on record for one of the names"))
            elif not shared:
                proposals.append(Proposal((a, b), kind, "the HPD business addresses differ"))
            elif not usable:
                proposals.append(Proposal((a, b), kind, "the only shared address is a postal-address hub"))
            elif kind == "company" and not (hpd.officers_of.get(a, frozenset()) & hpd.officers_of.get(b, frozenset())):
                proposals.append(Proposal((a, b), kind, "HPD lists no officer in common"))
            else:
                how = "the same HPD business address" if kind == "person" else \
                    "the same HPD business address and an officer in common"
                merges_by_pair.append((a, b, kind, f"the names differ only in spelling and HPD lists {how}", None))
                parent[find(b)] = find(a)

    # Spelling variants of a managing agent or site manager (Fordham Bedford Housing Corp / Corporation / Housing.Corp):
    # merged when the names are alike AND HPD lists the same, non-hub business address for both. Kept in their own pass:
    # these names are not owners and never feed the owner shares.
    manager_lots: dict[str, set[str]] = {}
    for name, lots in hpd.manager_side.items():
        manager_lots[name] = set(lots)
        parent.setdefault(name, name)
    managers = sorted(manager_lots)
    for a, b in combinations(managers, 2):
        if not (similar_people(a, b) or similar_managers(a, b)):
            continue
        # A shared address that is a hub for unrelated landlords still counts here: the names are near-identical and
        # the question is only whether two spellings are one manager.
        shared = {address_key(x) for x in hpd.manager_addresses.get(a, ())} & {address_key(x) for x in hpd.manager_addresses.get(b, ())}
        if shared:
            merges_by_pair.append((a, b, "company" if similar_managers(a, b) else "person",
                                   "the names differ only in spelling or abbreviation and HPD lists the same business address", None))
            parent[find(b)] = find(a)
    for name, lots in manager_lots.items():
        lots_of.setdefault(name, set()).update(lots)

    groups: dict[str, list[str]] = {}
    for n in lots_of:
        groups.setdefault(find(n), []).append(n)
    canonical: dict[str, str] = {}
    merges: list[Merge] = []
    for members in groups.values():
        best = sorted(members, key=lambda n: (n not in hpd.registrations, -len(lots_of[n]), n))[0]  # prefer the HPD-registered name
        for n in members:
            canonical[n] = best
        if len(members) > 1:
            pair = next(m for m in merges_by_pair if m[0] in members)
            merges.append(Merge(tuple(sorted(members)), best, pair[2], pair[3], pair[4]))

    def regs(names) -> str:
        ids = sorted({r for n in names for r in hpd.registrations.get(n, ())})
        return "HPD registrations: " + (", ".join(ids[:5]) + (f" (and {len(ids) - 5} more)" if len(ids) > 5 else "") if ids else "none listed")

    for m in sorted(merges, key=lambda m: m.names):
        lots = sorted({b for n in m.names for b in lots_of[n]})
        ledger.add(
            kind="merge", claim=f"Treated as one {m.kind}: {' and '.join(m.names)}; {m.reason}.", role="context",
            tier="none", source=m.source or regs(m.names), query_id=queries.LOT_HPD_CONTACTS.id, lots=lots,
            in_ad=[b for b in lots if b in in_ad], entities=m.names,
        )
    for p in sorted(proposals, key=lambda p: p.names):
        lots = sorted({b for n in p.names for b in lots_of[n]})
        ledger.add(
            kind="merge", claim=f"Possibly the same {p.kind}, not merged ({p.reason}): {' and '.join(p.names)}.",
            role="context", tier="none", source=regs(p.names), query_id=queries.LOT_HPD_CONTACTS.id, lots=lots,
            in_ad=[b for b in lots if b in in_ad], entities=p.names,
        )
    return ResolvedEntities(canonical=canonical, merges=tuple(merges), proposals=tuple(proposals))
