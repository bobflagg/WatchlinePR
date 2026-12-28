"""The verifier. Every sentence must cite existing ledger items and say nothing the cited items do not.

Checks (no model needed): citations exist; every number and every name in the sentence appears in the cited items (or in
the rubric's own verdict text); no "owns" wording; no other verdict's label; short enough. A rejected sentence gets one
rewrite from the writer, then is dropped. The verdict label is never taken from a sentence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from watchline.pr.ledger import Ledger
from watchline.pr.levels import LEVEL_LABELS
from watchline.pr.rubric import LABELS, Verdict

MAX_WORDS = 45
BANNED = re.compile(r"\b(owns?|owned by|owning|ownership by|guilty|illegal|fraud\w*|slumlord\w*|scheme\w*|criminal\w*|evict\w*|registered to|controls)\b", re.I)
NEGATIVE = re.compile(r"\b(not connected|unrelated|no connection)\b", re.I)   # "no link found in the records checked" is the allowed form
COMMON = {
    "assembly", "district", "hpd", "acris", "ad", "according", "the", "this", "these", "those", "one", "in", "a", "an", "it",
    "its", "they", "both", "each", "all", "only", "no", "most", "some", "there", "here", "of", "at", "by", "for", "and",
    "or", "on", "to", "from", "with", "as", "is", "are", "was", "were", "no", "not", "bronx", "new", "york", "city",
}
WORD = re.compile(r"[A-Za-z0-9&]+(?:[-'/.][A-Za-z0-9&]+)*")
NUMBER = re.compile(r"^\d[\d,]*(?:\.\d+)?%?$")


@dataclass(frozen=True)
class Result:
    kept: list[dict]
    dropped: list[dict]      # each with "problems"


def _norm(w: str) -> str:
    return w.lower().strip(".'-/")


def _number(w: str) -> str:
    return w.rstrip("%").replace(",", "")


def _vocabulary(texts: list[str]) -> tuple[set[str], set[str]]:
    words, numbers = set(), set()
    for t in texts:
        for w in WORD.findall(t):
            words.add(_norm(w))
            for part in re.split(r"[-'/.&]", w):
                words.add(_norm(part))
            if NUMBER.match(w):
                numbers.add(_number(w))
    return words, numbers


def check(sentence: dict, ledger: Ledger, verdict: Verdict) -> list[str]:
    problems = []
    text, cites = sentence["text"].strip(), sentence["cites"]
    if not text:
        return ["the sentence is empty"]
    known = {i.id for i in ledger.items}
    if not cites:
        problems.append("it cites no evidence")
    missing = [c for c in cites if c not in known]
    if missing:
        problems.append(f"it cites evidence that does not exist: {', '.join(missing)}")
    if sentence.get("origin") != "template" and len(WORD.findall(text)) > MAX_WORDS:   # template sentences list data
        problems.append(f"it is longer than {MAX_WORDS} words")
    if BANNED.search(text):
        problems.append(f"it uses wording the report may not use: '{BANNED.search(text).group(0)}'")
    if re.search(r"\bcurrent(ly)?\b", text, re.I) and missing == [] and not any(ledger.get(c).status == "current" for c in cites):
        problems.append("it says 'current' but no cited item is a current HPD registration")
    if NEGATIVE.search(text) and "does not show" not in text.lower() and "not show" not in text.lower():
        problems.append(f"it states a negative the records cannot show: '{NEGATIVE.search(text).group(0)}'; say 'no link found in the records checked'")
    lowered = text.lower()
    own = verdict.label.lower()
    if verdict.level is not None:
        for n, name in LEVEL_LABELS.items():
            if n != verdict.level and name.lower() in lowered:
                problems.append(f"it states a different level ('{name}')")
    for label in LABELS:
        low = label.lower()
        if low != own and low not in own and own not in low and low in lowered:
            problems.append(f"it states a different verdict ('{label}')")
    if missing:
        return problems
    cited = [ledger.get(c) for c in cites]
    allowed, allowed_numbers = _vocabulary(
        [i.claim for i in cited] + [e for i in cited for e in i.entities] + [verdict.label, verdict.detail] + [c[0] for c in verdict.clauses]
    )
    allowed_numbers |= {str(verdict.district_lots)}
    unsupported_names, unsupported_numbers = [], []
    for part in re.split(r"(?<=[.!?])\s+", text):          # the first word of each sentence is capitalized anyway
        for index, w in enumerate(WORD.findall(part)):
            if NUMBER.match(w):
                if _number(w) not in allowed_numbers:
                    unsupported_numbers.append(w)
            elif (w[0].isupper() and (index > 0 or w.isupper())) and _norm(w) not in COMMON and _norm(w) not in allowed:
                unsupported_names.append(w)
    if unsupported_numbers:
        problems.append(f"these numbers are not in the cited evidence: {', '.join(unsupported_numbers)}")
    if unsupported_names:
        problems.append(f"these names or words are not in the cited evidence: {', '.join(unsupported_names)}")
    return problems


def verify(sentences: list[dict], ledger: Ledger, verdict: Verdict, retry: Callable[[dict, list[str]], dict] | None = None) -> Result:
    kept, dropped, seen = [], [], set()
    for s in sentences:
        original = s
        problems = check(s, ledger, verdict)
        if problems and retry is not None:
            try:
                s = retry(s, problems)
                problems = check(s, ledger, verdict)
            except Exception as e:      # a failed rewrite is the same as no rewrite
                problems = problems + [f"the rewrite failed: {type(e).__name__}"]
        key = s["text"].strip().lower()
        if not problems and key in seen:
            problems = ["it repeats an earlier sentence"]
        if problems:
            dropped.append({**original, "problems": problems})   # show the sentence as first written
        else:
            seen.add(key)
            kept.append(s)
    return Result(kept, dropped)
