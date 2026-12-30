"""Claim validator (specs/research-phase.md): checks a researched claim against its source before it reaches the ledger.

A claim from the web agent carries the entity it is about, its role, the page URL, the retrieval date and the passage
it rests on. Three checks, in this order, and the first failure ends it:
  1. the URL is https, and its site is classed (an official site on the allowlist, or any other site: a lead only);
  2. the passage is really on the fetched page, and it names the entity;
  3. a separate model pass, with its own prompt, judges whether the passage supports the claim.
Supported claims become `lead` ledger items. Everything else becomes a `rejected` item for the appendix, with the reason. No
claim raises a level here: only a court order or an HPD record can, and only after a pause (R5). Without a model nothing can be
judged, so every claim that passes check 2 is left unresolved.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from datetime import date
from urllib.parse import urlparse

from watchline.pr.ledger import Ledger
from watchline.pr.names import normalize_name
from watchline.pr.report_writer import LLM

OFFICIAL = ("nycourts.gov", "nyc.gov", "ny.gov", "data.cityofnewyork.us")   # may yield a court order or HPD record (R5)
ARCHIVES = ("courtlistener.com",)   # copies of court dockets: a lead worded as a docket, never an official record (R5)
MAX_PASSAGE = 500
NEAR = 500          # characters before the passage in which the entity may be named
SUPPORTED, UNSUPPORTED, UNRESOLVED = "supported", "unsupported", "unresolved"

JUDGE_SYSTEM = """You check one claim against one passage from a web page. You do not know anything else.
Answer with JSON only: {"verdict": "supported" | "unsupported" | "unresolved", "reason": "under 20 words"}.
- supported: the passage states what the claim says, about the same person or company, with no more certainty than the passage has.
- unsupported: the passage says something different, is about someone else, or the claim says more than the passage does (for example a name match presented as an ownership fact).
- unresolved: the passage is too vague or cut off to tell.
In "reason", say in under 20 words what the passage lacks or contradicts.
You may also be given the text just before the passage. Use it only to see who "the receiver" or "the defendant" refers to; the claim must still rest on the passage.
Judge only the words you are given."""


@dataclass(frozen=True)
class Claim:
    entity: str          # the person or company the claim is about
    text: str            # the agent's own words, if any: only checked for addresses, never shown or kept
    url: str
    retrieved: str       # YYYY-MM-DD
    passage: str         # words from the page the claim rests on (500 characters at most)
    capacity: str | None = None   # "receiver", "operator" or None

    @property
    def statement(self) -> str:
        """What the judge is asked about: code-made, so it says no more than that the passage names the party in a role."""
        return self.named([self.entity])

    def named(self, entities: list[str] | tuple[str, ...]) -> str:
        role = "a court-appointed receiver or administrator" if self.capacity == "receiver" else "an owner, manager or operator"
        return f"{' and '.join(entities)} {'is' if len(entities) == 1 else 'are'} named as {role}"

    def sentence(self, private: tuple[str, ...] = (), entities: list[str] | tuple[str, ...] | None = None, keep: tuple[str, ...] = ()) -> str:
        """The line that reaches the ledger. Code-made and stand-alone: who, in what role, where, and the passage itself."""
        host = (urlparse(self.url).hostname or "a web page").removeprefix("www.")
        return f"{self.named(entities or [self.entity])} in this passage from {host}: \u201c{scrub(self.passage.strip(), private, keep)}\u201d"


@dataclass(frozen=True)
class Result:
    claim: Claim
    verdict: str         # supported, unsupported or unresolved
    reason: str
    source_class: str    # official, other or invalid
    item_id: str | None = None


def source_class(url: str) -> str:
    """official for an https page on the allowlist, archive for a copy of court dockets, other for any other https page, invalid for anything else."""
    parts = urlparse(url or "")
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or "." not in host:
        return "invalid"
    on = lambda ds: any(host == d or host.endswith("." + d) for d in ds)  # noqa: E731
    return "official" if on(OFFICIAL) else "archive" if on(ARCHIVES) else "other"


def _flat(text: str) -> str:
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", text).strip().casefold()


def passage_on_page(passage: str, page_text: str) -> bool:
    p = _flat(passage)
    return len(p) >= 20 and p in _flat(page_text)


def names_entity(passage: str, entity: str) -> bool:
    """Every word of the entity's name (of 3 letters or more) appears in the passage."""
    words = [w for w in normalize_name(entity).split() if len(w) >= 3]
    flat = _flat(normalize_name(passage))
    return bool(words) and all(w.casefold() in flat for w in words)


_ORDER = re.compile(r"\b(appoint\w*|designat\w*|order\w*|direct\w*|grant\w*)\b", re.I)
_ROLE = re.compile(r"\b(receiver|administrator)\b", re.I)


def is_order(passage: str) -> bool:
    """The passage says an order appoints or names a receiver or administrator (a docket caption alone does not)."""
    return bool(_ORDER.search(passage) and _ROLE.search(passage))


def context_before(passage: str, page_text: str, entity: str) -> str | None:
    """None when the entity is not named in the passage or in the NEAR characters before it on the page; else those characters
    ('' when the passage itself names it)."""
    if names_entity(passage, entity):
        return ""
    flat, p = _flat(page_text), _flat(passage)
    at = flat.find(p)
    before = flat[max(0, at - NEAR):at] if at >= 0 else ""
    return before if names_entity(before, entity) else None


def judge(llm: LLM | None, claim: Claim, before: str = "") -> tuple[str, str]:
    if llm is None:
        return UNRESOLVED, "no model was available to check the claim against its passage"
    try:
        raw = llm(JUDGE_SYSTEM, f"Claim about {claim.entity}: {claim.statement}\n\n" + (f"Text just before the passage: {before}\n\n" if before else "")
                  + f"Passage: {claim.passage}")
        data = json.loads(raw[raw.index("{"): raw.rindex("}") + 1])
        verdict = data.get("verdict")
        if verdict in (SUPPORTED, UNSUPPORTED, UNRESOLVED):
            return verdict, str(data.get("reason") or "").strip()[:200]
    except Exception:   # an unreadable answer is not support
        pass
    return UNRESOLVED, "the model's answer could not be read"


def _reject(ledger: Ledger, claim: Claim, reason: str, private: tuple[str, ...] = (), keep: tuple[str, ...] = ()) -> str:
    return ledger.add(kind="rejected", role="context", tier="none", made_by="llm", query_id="research", entities=(claim.entity,),
                      source=f"Researched claim, not used: {claim.url} (retrieved {claim.retrieved})",
                      claim=f"Not used ({scrub(reason, private, keep)}): {claim.sentence(private, keep=keep)}").id


def states_address(text: str, private: tuple[str, ...]) -> bool:
    flat = _flat(normalize_name(text))
    return any(_flat(normalize_name(a)) in flat for a in private if normalize_name(a))


def redact(text: str, private: tuple[str, ...]) -> str:
    """The text with any of the private addresses replaced by [address], for files that are kept."""
    for a in private:
        text = re.sub(re.escape(a), "[address]", text, flags=re.I) if a else text
    return text


_STREET = r"(?:AVE(?:NUE)?|ST(?:REET)?|RD|ROAD|BLVD|BOULEVARD|PL(?:ACE)?|DRIVE|CONCOURSE|PKWY|PARKWAY|TERRACE|BROADWAY)"
_ADDRESS = re.compile(
    rf"\b\d{{1,6}}(?:-\d{{1,4}})?[A-Z]?\s+(?:[A-Z0-9.'-]+\s+){{0,4}}?{_STREET}\b\.?"
    r"(?:,?\s*(?:APT|UNIT|SUITE|STE|FL|FLOOR|#)\s*[A-Z0-9-]+|\s+\d{1,4}[A-Z]?\b)?"
    r"(?:,?\s+[A-Z][A-Z. ]*?,\s*(?:NY|NJ|CT|NEW YORK|NEW JERSEY|CONNECTICUT)\s*,?\s*\d{5}(?:-\d{4})?)?", re.I)


def scrub(text: str, private: tuple[str, ...] = (), keep: tuple[str, ...] = ()) -> str:
    """Passage text for the ledger and saved files: the searched addresses, and any other street address a page prints (a person's
    business address, a company's office), become [address]. The core buildings' own addresses (`keep`) stay."""
    text = redact(text, private)
    kept = [_flat(normalize_name(k)) for k in keep if normalize_name(k)]
    return _ADDRESS.sub(lambda m: m.group(0) if any(k and k in _flat(normalize_name(m.group(0))) for k in kept) else "[address]", text)


def validate_claims(claims: list[Claim], pages: dict[str, str], llm: LLM | None, ledger: Ledger, private: tuple[str, ...] = (),
                    keep: tuple[str, ...] = ()) -> list[Result]:
    """`pages` maps each URL the agent fetched to its text. A claim whose URL was not fetched cannot pass check 2.
    `private` are HPD business addresses the agent searched with: a claim may not state one."""
    out: list[Result] = []
    for c in claims:
        if states_address(c.text, private):
            out.append(Result(c, UNSUPPORTED, "the claim states an address", source_class(c.url), _reject(ledger, c, "the claim states an address", private, keep)))
            continue
        cls = source_class(c.url)
        if cls == "invalid":
            out.append(Result(c, UNSUPPORTED, "the source is not an https page", cls, _reject(ledger, c, "the source is not an https page", private, keep)))
            continue
        page = pages.get(c.url)
        if page is None or len(c.passage) > MAX_PASSAGE or not passage_on_page(c.passage, page):
            why = "the page was not fetched" if page is None else "the passage is too long" if len(c.passage) > MAX_PASSAGE else "the passage is not on the page"
            out.append(Result(c, UNSUPPORTED, why, cls, _reject(ledger, c, why, private, keep)))
            continue
        before = context_before(c.passage, page, c.entity)
        if before is None:
            out.append(Result(c, UNSUPPORTED, "the passage does not name them", cls, _reject(ledger, c, "the passage does not name them", private, keep)))
            continue
        verdict, reason = judge(llm, c, before)
        if verdict != SUPPORTED:
            why = f"{verdict}: {reason}" if reason else verdict
            out.append(Result(c, verdict, reason, cls, _reject(ledger, c, why, private, keep)))
            continue
        twin = next((i for i in ledger.items if i.kind == "lead" and i.made_by == "llm" and i.capacity == c.capacity
                     and _flat(c.passage) in _flat(i.claim) and f"({c.url}" in i.source.replace("Lead, not verified: ", "(")), None)
        if twin is not None:   # the same passage names a second party (a receiver and its principal): one lead, both names
            if c.entity not in twin.entities:
                ledger.reword(twin.id, c.sentence(private, twin.entities + (c.entity,), keep), twin.entities + (c.entity,))
            out.append(Result(c, SUPPORTED, reason, cls, twin.id))
            continue
        site = {"official": "an official site", "archive": "a court record archive"}.get(cls, "a site that is not an official record")
        item = ledger.add(kind="lead", role="context", tier="none", made_by="llm", query_id="research", entities=(c.entity,),
                          source=f"Lead, not verified: {c.url} ({site}, retrieved {c.retrieved})", claim=c.sentence(private, keep=keep),
                          capacity=c.capacity if c.capacity != "receiver" or (cls in ("official", "archive") and is_order(c.passage)) else None, as_of=c.retrieved)
        out.append(Result(c, SUPPORTED, reason, cls, item.id))
    return out
