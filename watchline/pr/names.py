"""Plain-text normalizers for names and addresses. Exact normalization only; fuzzy merges belong to resolve_entities."""

from __future__ import annotations

import re

_PUNCT = re.compile(r"[^\w\s&/-]")
_SPACE = re.compile(r"\s+")
_CITY = {"BX": "BRONX", "BKLYN": "BROOKLYN", "BKLN": "BROOKLYN", "MANHATTAN": "NEW YORK", "NY": "NEW YORK", "NYC": "NEW YORK"}


def normalize_name(name: str | None) -> str:
    """Uppercase, drop punctuation, collapse spaces. 'Nicolas  Benhammou,' -> 'NICOLAS BENHAMMOU'."""
    if not name:
        return ""
    return _SPACE.sub(" ", _PUNCT.sub(" ", name.upper())).strip()


def contact_name(row: dict) -> str:
    """The HPD contact's display name: the company if there is one, else first and last name."""
    company = normalize_name(row.get("corporationname"))
    if company:
        return company
    return normalize_name(f"{row.get('firstname') or ''} {row.get('lastname') or ''}")


def office_address(row: dict) -> str:
    """A contact's business address without the apartment or suite, or '' when it has none."""
    if not row.get("businessstreetname"):
        return ""
    city = normalize_name(row.get("businesscity"))
    city = _CITY.get(city, city)
    text = normalize_name(f"{row.get('businesshousenumber') or ''} {row.get('businessstreetname')}")
    return f"{text} {city}".strip()


_UNIT_MARKER = re.compile(r"^(UNIT|APT|STE|SUITE|FL|FLOOR|RM|ROOM)\d*$|^#")
_UNIT_TAIL = re.compile(r"^(\d+[A-Z]?|NA|N/A)$")
_SUFFIXES = {
    "AVENUE", "AVE", "STREET", "ST", "ROAD", "RD", "BOULEVARD", "BLVD", "PLAZA", "PARKWAY", "PKWY", "CONCOURSE",
    "DRIVE", "DR", "PLACE", "PL", "LANE", "WAY", "TERRACE", "TER", "SQUARE", "COURT", "CT", "BROADWAY",
}


def street_prefix(address: str | None) -> str:
    """The street part of a graph business address, without unit, floor or city:
    '66 MINEOLA AVENUE UNIT3, R H NY' -> '66 MINEOLA AVENUE'. Used to find every node at one building."""
    tokens = normalize_name((address or "").split(",")[0]).split()
    for i, token in enumerate(tokens):
        if i >= 2 and _UNIT_MARKER.match(token):
            tokens = tokens[:i]
            break
    while len(tokens) > 3 and _UNIT_TAIL.match(tokens[-1]) and tokens[-2] in _SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


_DIRECTIONS = {"N", "S", "E", "W", "NORTH", "SOUTH", "EAST", "WEST"}


def address_key(address: str | None) -> str:
    """A short key for comparing two business addresses that differ in spelling or detail:
    house number and street name, without street type, unit or city ('262 WEST 38TH STREET NEW YORK' and
    '262 WEST 38TH NEW YORK' both give '262 WEST 38TH'; '66 MINEOLA AVENUE ROSLYN HEIGHTS' gives '66 MINEOLA')."""
    tokens = [re.sub(r"^(\d+)(ST|ND|RD|TH)$", r"\1", t) for t in normalize_name(address).split()
              if t not in _SUFFIXES or t == "BROADWAY"]
    if len(tokens) < 2:
        return " ".join(tokens)
    take = 3 if tokens[1] in _DIRECTIONS and len(tokens) > 2 else 2
    return " ".join(tokens[:take])


_UPPER = {"LLC", "HDFC", "LP", "II", "III", "IV", "HPD", "NYC", "NY", "HDFCS", "LLP"}


def nice_case(text: str) -> str:
    """'100E 182ND STREET HOUSING DEVELOPMENT FUND CO INC' -> '100E 182nd Street Housing Development Fund Co Inc'."""
    words = []
    for w in text.split():
        if w.upper() in _UPPER:
            words.append(w.upper())
        elif re.fullmatch(r"\d+(ST|ND|RD|TH)", w.upper()):
            words.append(w.lower())
        elif re.fullmatch(r"\d+[A-Za-z]?", w):
            words.append(w.upper())
        else:
            words.append(w.capitalize())
    return " ".join(words)
