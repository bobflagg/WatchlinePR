"""A reviewer for the masked-address triage rows that the script could not settle (see masked_address_review_task.md).

For each row in the REVIEW and "REVIEW: possibly over-masked" buckets it:
  1. collect_sql  - reads who sits at the address in HPD (hpd_contacts) and boils it down to a few signals;
  2. search_web   - a few Tavily searches on the address and the most frequent names (snippets only; leads, not proof);
  3. decide       - one model call that proposes MASK / DO NOT MASK / UNSURE (or KEEP MASKED / UNMASK / UNSURE);
  4. guard        - code that turns any change (MASK, UNMASK) into UNSURE unless the HPD signals and a first-party web source
                    back it and the model gives the same answer on a second, independent pass.

The status quo is always allowed (DO NOT MASK for a candidate, KEEP MASKED for a masked row). Over-masking costs more than
under-masking, so MASK needs a hub pattern in HPD and UNMASK needs a one-operator pattern. Without a model or search the
run still fills the HPD signals and returns UNSURE. A person checks every MASK and UNMASK; nothing here edits the list (scripts/apply_masked_decisions.py does that, after approval).

1,000 or more DOS process-address entities settle a row without a search or a model call: a masked row stays masked, a proposed row becomes a MASK for a person to approve.

Read-only. The node functions are plain; `build_graph` wires the same nodes into a LangGraph graph.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol, TypedDict
from urllib.parse import urlparse

from watchline.pr.masked_triage import COMPASS, Runner, graph_prefix, parse
from watchline.pr.queries import Query

LLM = Callable[[str, str], str]

CANDIDATE_BUCKET = "REVIEW"
MASKED_BUCKET = "REVIEW: possibly over-masked"
ALLOWED = {
    CANDIDATE_BUCKET: ("MASK", "DO NOT MASK", "UNSURE"),
    MASKED_BUCKET: ("KEEP MASKED", "UNMASK", "UNSURE"),
}
CHANGES = {"MASK", "UNMASK"}
DEFAULT_BUCKETS = tuple(ALLOWED)
EXTRA_COLUMNS = ("sql_signals", "evidence")
BLOCKED_HOSTS = ("whoownswhat",)        # its portfolio pages are built on the address links under test: never evidence
BANNED = re.compile(r"\b(owns|owned by|owners? of|(?:they|it|he|she|who|which|that) own|not connected|unrelated|no connection)\b", re.I)
# Directory, aggregator, people-search and advocacy sites: leads only. A MASK or UNMASK needs a source that is not one of these.
LEAD_ONLY_HOSTS = (
    "opengovny", "opendatany", "opengovus", "bizprofile", "pincusco", "datanyze", "mapquest", "pitchbook", "openigloo",
    "metrodeeds", "causeiq", "propublica", "unhp.org", "openviolations", "trellis", "opencorporates", "dnb.com", "zoominfo",
    "linkedin", "yelp", "yellowpages", "manta.com", "buzzfile", "crunchbase", "rocketreach", "signalhire", "courtlistener",
    "youtube", "vimeo", "facebook", "instagram", "twitter", "x.com", "reddit", "wikipedia", "nyrej", "cityrealty", "streeteasy", "zillow",
)

OFFICER_ROLES = ("HeadOfficer", "Officer", "IndividualOwner")
NOISE_WORDS = {
    "CORP", "CORPORATION", "INC", "INCORPORATED", "LLC", "LP", "LTD", "CO", "COMPANY", "THE", "OF",
    "PROP", "PROPERTY", "PROPERTIES", "SER", "SERV", "SERVICE", "SERVICES", "MGMT", "MGT", "MANAGEMENT", "REALTY", "GROUP",
}


@dataclass(frozen=True)
class Limits:
    hub_officers: int = 15          # MASK needs at least this many distinct officer names (spelling variants merged)
    hub_top_share: float = 0.5      # ... and the two most frequent officers on at most this share of registrations
    operator_officers: int = 8      # UNMASK needs at most this many distinct officer names
    operator_top_share: float = 0.6 # ... and the two most frequent officers on at least this share
    min_registrations: int = 10     # no change on fewer registrations than this
    name_searches: int = 3          # web searches on top names, after the one on the address
    dos_keep_entities: int = 1000    # a masked row whose list record shows this many DOS process-address entities stays masked


# ---------- the SQL collector ----------

ROLE_NAMES = Query(
    "Q-masked-review-names",
    r"""
SELECT type, coalesce(nullif(corporationname, ''), trim(coalesce(firstname, '') || ' ' || coalesce(lastname, ''))) AS who,
       count(DISTINCT registrationid) AS registrations
FROM hpd_contacts
WHERE businesshousenumber = ANY(%(houses)s) AND businessstreetname ~* %(street)s
  AND (%(zip)s = '' OR left(businesszip, 5) = %(zip)s)
GROUP BY 1, 2
ORDER BY registrations DESC
LIMIT 3000
""",
)

ROLE_TOTAL = Query(
    "Q-masked-review-total",
    r"""
SELECT count(DISTINCT registrationid) AS registrations
FROM hpd_contacts
WHERE businesshousenumber = ANY(%(houses)s) AND businessstreetname ~* %(street)s
  AND (%(zip)s = '' OR left(businesszip, 5) = %(zip)s)
""",
)


def street_pattern(address: str) -> str:
    """A Postgres regex for the street as people type it into HPD: 'EAST 149TH STREET', 'E 149 ST', '149'."""
    p = parse(address)
    if p.w1 in COMPASS.values():
        initial = next(k for k, v in COMPASS.items() if v == p.w1)
        second = re.sub(r"[^A-Z0-9]", "", p.w2)
        tail = rf"{second}(ST|ND|RD|TH)?" if second.isdigit() else second
        return rf"^({initial}|{p.w1})\.?\s*{tail}\M"
    w1 = re.sub(r"[^A-Z0-9]", "", p.w1)
    return rf"^{w1}(ST|ND|RD|TH)?\M" if w1.isdigit() else rf"^{w1}\M"


def house_numbers(address: str) -> list[str]:
    house = parse(address).house
    return sorted({house, house.replace("-", "")})


def name_key(who: str) -> str:
    """One key for the spellings of a name: 'LANGSAM PROP. SER. CORP.' and 'LANGSAM PROPERTY SERVICES CORP' are one."""
    tokens = [t for t in re.sub(r"[^A-Z0-9 ]", " ", who.upper()).split() if t not in NOISE_WORDS]
    return " ".join(tokens) or who.upper().strip()


@dataclass
class Signals:
    registrations: int = 0
    officers: int = 0               # distinct officer names, spelling variants merged
    agents: int = 0
    owners: int = 0
    top_share: float = 0.0          # the two most frequent officers' registrations / all registrations (upper bound)
    top_officers: list[tuple[str, int]] = field(default_factory=list)
    top_agents: list[tuple[str, int]] = field(default_factory=list)

    def summary(self) -> str:
        return (f"{self.registrations} registrations; {self.officers} officer names, {self.agents} agent names, "
                f"{self.owners} owner names; top two officers cover about {round(self.top_share * 100)}%")


def collect_signals(address: str, zip_code: str, run_sql: Runner, top: int = 6) -> Signals:
    params = {"houses": house_numbers(address), "street": street_pattern(address), "zip": (zip_code or "")[:5]}
    total = run_sql(ROLE_TOTAL, params)
    rows = run_sql(ROLE_NAMES, params)
    sig = Signals(registrations=int(total[0]["registrations"]) if total else 0)
    groups: dict[str, dict[str, int]] = {"officer": {}, "agent": {}, "owner": {}}
    for r in rows:
        kind = ("officer" if r["type"] in OFFICER_ROLES else "agent" if r["type"] == "Agent"
                else "owner" if r["type"] in ("CorporateOwner",) else "")
        if not kind or not (r["who"] or "").strip():
            continue
        key = name_key(r["who"])
        groups[kind][key] = max(groups[kind].get(key, 0), int(r["registrations"]))   # variants overlap, so take the larger
    ranked = {k: sorted(v.items(), key=lambda kv: -kv[1]) for k, v in groups.items()}
    sig.officers, sig.agents, sig.owners = (len(groups["officer"]), len(groups["agent"]), len(groups["owner"]))
    sig.top_officers, sig.top_agents = ranked["officer"][:top], ranked["agent"][:top]
    if sig.registrations:
        sig.top_share = min(1.0, sum(n for _, n in ranked["officer"][:2]) / sig.registrations)
    return sig


def hub_pattern(sig: Signals, limits: Limits = Limits()) -> bool:
    return (sig.registrations >= limits.min_registrations and sig.officers >= limits.hub_officers
            and sig.top_share <= limits.hub_top_share)


def operator_pattern(sig: Signals, limits: Limits = Limits()) -> bool:
    return (sig.registrations >= limits.min_registrations and sig.officers <= limits.operator_officers
            and sig.top_share >= limits.operator_top_share)


# ---------- web research ----------

class Search(Protocol):
    def search(self, query: str, domains: tuple[str, ...] = ()) -> list[Any]: ...


def search_queries(address: str, zip_code: str, sig: Signals, limits: Limits = Limits()) -> list[str]:
    queries = [f'"{address.title()}" {zip_code} NYC company office'.replace("  ", " ").strip()]
    seen: set[str] = set()
    for name, _ in sig.top_agents + sig.top_officers:
        if name not in seen and len(seen) < limits.name_searches:
            seen.add(name)
            queries.append(f'"{name.title()}" New York property management')
    return queries


def usable(url: str) -> bool:
    return bool(url) and not any(b in urlparse(url).netloc.lower() for b in BLOCKED_HOSTS)


def first_party(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return usable(url) and not any(h in host for h in LEAD_ONLY_HOSTS)


def banned_words(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in BANNED.finditer(text or "")})


def gather_hits(tools: Search | None, queries: list[str]) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    seen: set[str] = set()
    for q in queries if tools else []:
        try:
            found = tools.search(q)
        except Exception as e:   # a failed search is a missing lead, never a reason to stop the run
            hits.append({"query": q, "title": "search failed", "url": "", "snippet": type(e).__name__})
            continue
        for h in found:
            if usable(h.url) and h.url not in seen:
                seen.add(h.url)
                hits.append({"query": q, "title": h.title, "url": h.url, "snippet": h.snippet[:400]})
    return hits


# ---------- what the list already records ----------

def list_count(row: dict[str, str], column: str) -> int:
    """A count from a list column (blank, or with thousands separators, is read safely); 0 when there is none."""
    digits = re.sub(r"[^\d]", "", str(row.get(column) or ""))
    return int(digits) if digits else 0


def list_record(row: dict[str, str]) -> str:
    """One line for the prompt from the list columns of a row (blank for a candidate, which is not on the list)."""
    parts = []
    if row.get("match"):
        parts.append(f"match={row['match']}")
    if row.get("list_kind"):
        parts.append(f"kind={row['list_kind']}")
    if list_count(row, "dos_process_entities"):
        parts.append(f"{list_count(row, 'dos_process_entities'):,} entities use it as their DOS process address")
    if list_count(row, "hpd_agent_registrations"):
        parts.append(f"{list_count(row, 'hpd_agent_registrations'):,} HPD registrations name it as an agent address")
    if row.get("basis"):
        parts.append(f"basis: {row['basis'][:200]}")
    return "; ".join(parts)


def dos_decision(row: dict[str, str], limits: Limits) -> str:
    """The decision that the list's DOS count alone settles, or "". 1,000 or more entities using the address as their DOS
    process address (an official record) points to a shared service address: a masked row stays masked, and a proposed row
    becomes a MASK that a person still has to approve. Fewer is not enough, since one operator with a few hundred LLCs can use
    its own office as the process address."""
    if list_count(row, "dos_process_entities") < limits.dos_keep_entities:
        return ""
    return "KEEP MASKED" if kind(row) == MASKED_BUCKET else "MASK"


def dos_keeps_masked(row: dict[str, str], limits: Limits) -> bool:
    return bool(dos_decision(row, limits))


# ---------- the decision ----------

def kind(row: dict[str, str]) -> str:
    """Which answers a row may get: a masked address (KEEP MASKED / UNMASK) or a candidate (MASK / DO NOT MASK).
    Rows from other buckets, used for calibration, go by their status."""
    return MASKED_BUCKET if row.get("bucket") == MASKED_BUCKET or row.get("status") == "existing" else CANDIDATE_BUCKET


SYSTEM = """You review one NYC business address for a landlord-portfolio map. If an address is shared by many separate
landlords (management or agent company, law or accounting office, mail drop, registered-agent service), links made only
because they share it are misleading, and it belongs on a masked list. If it is the office of one operator, masking it hides
real links.

Errors are not equal: wrongly masking an operator's office costs more than leaving a hub unmasked. If you cannot show it
is a hub, do not mask it. Answer UNSURE when the evidence is thin or mixed.

You get HPD registration facts (names at the address from public records) and web search snippets. Snippets and outside
sites are leads, not proof. Anything that rests only on a directory, aggregator or people-search page (for example a
person's job title, or who runs a company) must be worded as something a snippet suggests, not as a fact.

Only a change needs a strong source. A MASK or UNMASK needs at least one source that is not a directory or aggregator (the
company's own site, or an official or primary record), listed in "evidence"; without one, answer UNSURE. KEEP MASKED and
DO NOT MASK leave the list as it is: give them when the HPD pattern and the snippets, directories included, point that way, and
say in the reason how much of it rests on directory pages.

The masked list may record, for the address, how many entities use it as their process address with the NY Department of State
and how many HPD registrations name it as an agent address. Both are official records, not web leads: a high DOS count
suggests a shared service address (registered agent or similar) and supports KEEP MASKED or MASK, and a low or missing count
says little either way.

Wording: hedge ("appears", "suggests", "in the records checked"). Never say that anyone is or is not connected. Do not use
the words "own", "owns" or "owner of": say "owner on record", "registered as owner" or "listed as owner" instead. Do not use
"unrelated" or "no connection"; say "no link found in the records checked".

Reply with one JSON object and nothing else:
{"decision": "<one allowed value>", "reason": "<one or two sentences>", "evidence": ["<url from the snippets>", ...]}"""


def prompt(row: dict[str, str], sig: Signals, hits: list[dict[str, str]]) -> str:
    allowed = ", ".join(ALLOWED[kind(row)])
    names = lambda items: "; ".join(f"{n} ({c})" for n, c in items) or "none"   # noqa: E731
    lines = [
        f"Address: {row['address']} {row.get('zip', '')}".strip(),
        f"Bucket: {row['bucket']}   Why flagged: {row.get('why', '')}",
        f"Allowed decisions: {allowed}",
        f"HPD: {sig.summary()}",
        *([f"Masked list record: {list_record(row)}"] if list_record(row) else []),
        f"Most frequent officers/owners (registrations): {names(sig.top_officers)}",
        f"Most frequent agents (registrations): {names(sig.top_agents)}",
        "Web snippets:",
    ]
    lines += [f"- [{h['url']}] {h['title']}: {h['snippet']}" for h in hits if h["url"]] or ["- none"]
    return "\n".join(lines)


def parse_answer(text: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def flag_wording(reason: str) -> str:
    bad = banned_words(reason)
    return f"[check wording: {', '.join(bad)}] {reason}" if bad else reason


def guard(bucket: str, answer: dict[str, Any], sig: Signals, hits: list[dict[str, str]], limits: Limits = Limits(),
          raw: str = "") -> tuple[str, str, list[str]]:
    """(decision, reason, evidence urls). A change is kept only when HPD and a web source back it; anything else is UNSURE."""
    decision = str(answer.get("decision", "")).strip().upper()
    reason = str(answer.get("reason", "")).strip()
    known = {h["url"] for h in hits if h["url"]}
    evidence = [u for u in answer.get("evidence", []) if isinstance(u, str) and u in known] if isinstance(answer.get("evidence"), list) else []
    if decision not in ALLOWED[bucket]:
        shown = " ".join((raw or "").split())[:200]
        return "UNSURE", "The model's answer was not usable, so no decision was made." + (f" It answered: {shown}" if shown else " It returned no text."), []
    if decision in CHANGES:
        backed = hub_pattern(sig, limits) if decision == "MASK" else operator_pattern(sig, limits)
        if not backed:
            return "UNSURE", f"The model suggested {decision}, but the HPD pattern ({sig.summary()}) does not clearly support it. {reason}".strip(), evidence
        if not evidence:
            return "UNSURE", f"The model suggested {decision}, but no web source from the searches was cited. {reason}".strip(), []
        if not any(first_party(u) for u in evidence):
            return "UNSURE", (f"The model suggested {decision}, but every cited source is a directory, aggregator or similar lead; "
                              f"none is the company's own site or an official record. {reason}").strip(), evidence
    return decision, flag_wording(reason), evidence


# ---------- the graph ----------

class State(TypedDict, total=False):
    row: dict[str, str]
    signals: Signals
    hits: list[dict[str, str]]
    answer: dict[str, Any]
    second: dict[str, Any]
    raw: str
    decision: str
    reason: str
    evidence: list[str]


@dataclass
class Deps:
    run_sql: Runner
    tools: Search | None = None
    llm: LLM | None = None
    limits: Limits = field(default_factory=Limits)


def build_nodes(deps: Deps) -> dict[str, Callable[[State], State]]:
    def collect_sql(state: State) -> State:
        row = state["row"]
        return {"signals": collect_signals(row["address"], row.get("zip", ""), deps.run_sql)}

    def search_web(state: State) -> State:
        row, sig = state["row"], state["signals"]
        if dos_keeps_masked(row, deps.limits):
            return {"hits": []}
        return {"hits": gather_hits(deps.tools, search_queries(row["address"], row.get("zip", ""), sig, deps.limits))}

    def decide(state: State) -> State:
        if dos_keeps_masked(state["row"], deps.limits):
            return {"answer": {}, "second": {}, "raw": ""}
        if deps.llm is None:
            return {"answer": {}, "raw": ""}
        try:
            ask = prompt(state["row"], state["signals"], state["hits"])
            raw = deps.llm(SYSTEM, ask)
            answer = parse_answer(raw)
            bad = banned_words(str(answer.get("reason", "")))
            if bad:   # one retry: same facts, same answer, wording fixed
                again = deps.llm(SYSTEM, f"{ask}\n\nYour previous answer used wording that is not allowed ({', '.join(bad)}). "
                                         f"Give the same answer again as the JSON object, with the reason reworded.")
                if parse_answer(again).get("decision"):
                    raw, answer = again, parse_answer(again)
            second: dict[str, Any] = {}
            if str(answer.get("decision", "")).strip().upper() in CHANGES:   # a change must be proposed twice, independently
                second = parse_answer(deps.llm(SYSTEM, ask))
            return {"answer": answer, "second": second, "raw": raw}
        except Exception as e:   # one failed call leaves one row UNSURE
            return {"answer": {"decision": "UNSURE", "reason": f"The model call failed ({type(e).__name__})."}}

    def guard_node(state: State) -> State:
        if dos_keeps_masked(state["row"], deps.limits):
            n, d = list_count(state["row"], "dos_process_entities"), dos_decision(state["row"], deps.limits)
            where = "The masked list records" if d == "KEEP MASKED" else "The DOS records show"
            return {"decision": d, "evidence": [],
                    "reason": f"{where} {n:,} entities that use this address as their DOS process address, "
                              f"an official record that points to a shared service address."}
        if deps.llm is None:
            return {"decision": "UNSURE", "reason": f"No model was configured; HPD signals only: {state['signals'].summary()}.", "evidence": []}
        which = kind(state["row"])
        decision, reason, evidence = guard(which, state["answer"], state["signals"], state["hits"], deps.limits, state.get("raw", ""))
        if decision in CHANGES and guard(which, state.get("second", {}), state["signals"], state["hits"], deps.limits)[0] != decision:
            return {"decision": "UNSURE", "evidence": evidence,
                    "reason": f"The model suggested {decision} but did not give the same answer on a second pass. {reason}"}
        return {"decision": decision, "reason": reason, "evidence": evidence}

    return {"collect_sql": collect_sql, "search_web": search_web, "decide": decide, "guard": guard_node}


ORDER = ("collect_sql", "search_web", "decide", "guard")


def review_row(row: dict[str, str], deps: Deps) -> State:
    """Run the four nodes in order (the same ones build_graph wires up)."""
    nodes = build_nodes(deps)
    state: State = {"row": row}
    for name in ORDER:
        state.update(nodes[name](state))
    return state


def build_graph(deps: Deps):
    from langgraph.graph import END, START, StateGraph

    graph = StateGraph(State)
    nodes = build_nodes(deps)
    for name in ORDER:
        graph.add_node(name, nodes[name])
    graph.add_edge(START, ORDER[0])
    for a, b in zip(ORDER, ORDER[1:]):
        graph.add_edge(a, b)
    graph.add_edge(ORDER[-1], END)
    return graph.compile()


# ---------- the review file ----------

def address_key(row: dict[str, str]) -> tuple[str, str]:
    return graph_prefix(row["address"]), kind(row)


def effective_zips(rows: list[dict[str, str]]) -> dict[tuple[str, str], str]:
    """The ZIP to use for each address: a row without one takes the ZIP of its sibling rows (same building) when they agree,
    so a blank-ZIP spelling is searched in HPD the same way as the row that has a ZIP."""
    zips: dict[tuple[str, str], set[str]] = {}
    for r in rows:
        zips.setdefault(address_key(r), set()).add((r.get("zip") or "").strip()[:5])
    return {k: (next(iter(z - {""})) if len(z - {""}) == 1 else "") for k, z in zips.items()}


def apply_result(row: dict[str, str], state: State) -> None:
    """Fill decision, reason, sql_signals and evidence on a row of the review file."""
    row["decision"] = state["decision"]
    row["reason"] = state["reason"]
    row["sql_signals"] = state["signals"].summary()
    row["evidence"] = " ".join(state.get("evidence", []))


def bucket_tally(src: Path) -> dict[str, int]:
    with src.open(newline="") as f:
        tally: dict[str, int] = {}
        for r in csv.DictReader(f):
            tally[r.get("bucket", "")] = tally.get(r.get("bucket", ""), 0) + 1
    return tally


def review_file(src: Path, out: Path, deps: Deps, *, only: str | None = None, limit: int | None = None,
                buckets: tuple[str, ...] = DEFAULT_BUCKETS, min_nodes: int = 0,
                skip_done: bool = True, runner: Callable[[dict[str, str]], State] | None = None,
                progress: Callable[[str], None] = lambda _: None) -> dict[str, int]:
    """Review the rows of `buckets` (default: the two REVIEW buckets) and write the whole file, with the extra columns, to `out`."""
    with src.open(newline="") as f:
        reader = csv.DictReader(f)
        columns = list(reader.fieldnames or []) + [c for c in EXTRA_COLUMNS if c not in (reader.fieldnames or [])]
        rows = list(reader)
    run = runner or (lambda r: review_row(r, deps))
    zips = effective_zips(rows)
    reviewed: dict[tuple[str, str, str], State] = {}     # one review per address, shared by its spelling variants
    counts: dict[str, int] = {}
    done = 0
    for row in rows:
        if row.get("bucket") not in buckets or (only and only.lower() not in row["address"].lower()):
            continue
        if int(row.get("graph_nodes") or 0) < min_nodes:
            continue
        if skip_done and row.get("decision"):
            continue
        if limit is not None and done >= limit:
            break
        key = address_key(row)
        zip_code = (row.get("zip") or "").strip()[:5] or zips[key]
        state = reviewed.get(key + (zip_code,))
        if state is None:
            state = reviewed[key + (zip_code,)] = run({**row, "zip": zip_code})
        apply_result(row, state)
        counts[row["decision"]] = counts.get(row["decision"], 0) + 1
        done += 1
        progress(f"{row['address']} {row.get('zip', '')}: {row['decision']}")
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(rows)
    return counts
