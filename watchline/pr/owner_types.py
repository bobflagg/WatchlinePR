"""Classify a deed party's name into an owner type. Rules are plain patterns, not a judgment of anyone.

Types: hdfc, public, lender, llc, nonprofit, company, individual, unknown.
"nonprofit" is only assigned for company-style names with nonprofit keywords; names no rule recognizes are
returned as "company" or "unknown" so they can be reviewed (see DeedFindings.unreviewed).
"""

from __future__ import annotations

import csv
import re
from functools import lru_cache
from pathlib import Path

from watchline.pr.names import normalize_name

OVERRIDES_FILE = Path(__file__).parent / "data" / "owner_type_overrides.csv"
VALID_TYPES = {"hdfc", "public", "lender", "llc", "nonprofit", "company", "individual", "unknown"}


@lru_cache(maxsize=1)
def overrides() -> dict[str, str]:
    """Names a person has reviewed, with the evidence, kept in data/owner_type_overrides.csv. Edit by hand."""
    out: dict[str, str] = {}
    with OVERRIDES_FILE.open(newline="") as f:
        for row in csv.DictReader(f):
            if row["type"] not in VALID_TYPES:
                raise ValueError(f"bad type in {OVERRIDES_FILE.name}: {row['type']!r}")
            if not row["evidence"].strip() or not row["reviewed_by"].strip():
                raise ValueError(f"override for {row['name']!r} needs reviewed_by and evidence")
            out[normalize_name(row["name"])] = row["type"]
    return out

_HDFC = re.compile(r"\bHDFC\b|\bH D F C\b|HOUSING DEVELOPMENT FUND|HOUSING DEV FUND|HSG DEV FUND")
# ACRIS truncates and abbreviates: "HSNGDEV", "HOUSING DEVEL FUND", "AVENUEHOUSING DEVEL". A "housing ... dev..." name
# is treated as an HDFC but reported as inferred so a person can check it.
_HDFC_LOOSE = re.compile(r"(HOUSING|HOUSNG|HSNG|HSG)\s*(DEV|DVL)\w*|\bHS\W*DEV\w*")
_PUBLIC = re.compile(
    r"\b(CITY OF NEW YORK|NEW YORK CITY|NYC|HOUSING PRESERVATION|HOUSING AUTHORITY|DEPARTMENT OF|DEPT OF|"
    r"LAND BANK|STATE OF NEW YORK|UNITED STATES OF AMERICA|SECRETARY OF HOUSING|HUD)\b"
)
_LENDER = re.compile(
    r"\b(BANK|MORTGAGE|MTGE|FEDERAL NATIONAL|FANNIE MAE|FREDDIE MAC|TRUSTEE|TRUST COMPANY|SAVINGS|CREDIT UNION|"
    r"NATIONAL ASSOCIATION|FINANCIAL)\b"
)
_LLC = re.compile(r"\b(LLC|L L C|LLP|LP|L P)\b")
_COMPANY_SUFFIX = re.compile(r"\b(INC|CORP|CORPORATION|CO|COMPANY|ASSOCIATES|ASSOC|REALTY|HOLDINGS|PROPERTIES|GROUP|LTD)\b")
_NONPROFIT_WORDS = re.compile(
    r"\b(COMMUNITY|NEIGHBORHOOD|COALITION|FOUNDATION|ALLIANCE|COMMITTEE|SETTLEMENT|SUPPORTIVE|HOUSING CORP|"
    r"HOUSING CORPORATION|LEVERAGING|HOUSING PARTNERSHIP|URBAN HOMESTEADING)\b"
)

NETWORK_TYPES = {"hdfc", "nonprofit", "public"}  # owner types that count toward "network of separate owners"


def classify(name: str) -> str:
    n = normalize_name(name)
    if not n:
        return "unknown"
    if n in overrides():
        return overrides()[n]
    if _HDFC.search(n):
        return "hdfc"
    if _PUBLIC.search(n):
        return "public"
    if _LENDER.search(n):
        return "lender"
    if _HDFC_LOOSE.search(n):  # after public and lender, so "NYC HOUSING DEVELOPMENT CORP" stays public
        return "hdfc"
    if _LLC.search(n):
        return "llc"
    if _COMPANY_SUFFIX.search(n) or _NONPROFIT_WORDS.search(n):
        return "nonprofit" if _NONPROFIT_WORDS.search(n) else "company"
    if re.search(r"ETC\b", n) or re.search(r"\d", n):
        return "unknown"  # truncated ("...ETC") or street-number names: never guess a person
    if "," in (name or "") or len(n.split()) in (2, 3):
        return "individual"
    return "unknown"


def lot_owner_type(types: set[str]) -> str:
    """One type for a lot from the types of its latest-deed grantees."""
    if not types:
        return "no_deed"
    if "hdfc" in types and "llc" in types:
        return "hdfc_plus_llc"
    for t in ("hdfc", "public", "lender", "nonprofit", "llc", "company", "individual"):
        if t in types:
            return t
    return "unknown"


def is_inferred_hdfc(name: str) -> bool:
    """True when a name is typed HDFC only by the loose abbreviation pattern, not the strict one."""
    n = normalize_name(name)
    return bool(n) and n not in overrides() and classify(n) == "hdfc" and not _HDFC.search(n)


TYPE_NAMES = {
    "hdfc": "HDFC", "nonprofit": "Nonprofit", "public": "Public", "llc": "LLC", "hdfc_plus_llc": "HDFC + LLC",
    "company": "Company", "individual": "Individual", "unknown": "Unknown", "no_deed": "No deed on record",
}
