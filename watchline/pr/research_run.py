"""Running the research for one analysis and keeping what it found (specs/research-agent.md).

The web calls are not repeatable, so the graph runs them once and stores the ledger items they made as plain rows in its state.
Every later node rebuilds the analysis and replays those rows into the new ledger, so the report is the same on every re-run and
`--resume` never searches again. Nothing stored holds a page, or an address the agent searched with.
"""

from __future__ import annotations

import re
from typing import Any

from watchline.pr.ledger import Ledger, LedgerItem
from watchline.pr.research_agent import Tools, research
from watchline.pr.research_budget import Budget
from watchline.pr.research_questions import build_questions
from watchline.pr.report_writer import LLM

ROW_FIELDS = ("kind", "claim", "role", "tier", "source", "query_id", "lots", "in_ad", "entities", "source_date", "made_by", "supports",
              "level", "capacity", "as_of", "status", "outcome")
_URL = re.compile(r"^Lead, not verified: (\S+) \(")


def item_row(item: LedgerItem) -> dict[str, Any]:
    return {k: (list(v) if isinstance(v, tuple) else v) for k, v in ((f, getattr(item, f)) for f in ROW_FIELDS)}


def replay(ledger: Ledger, rows) -> None:
    """Add stored research items to a ledger, in order. Level and capacity set by a later step are not stored, so annotate again."""
    for r in rows:
        ledger.add(**{k: (tuple(v) if isinstance(v, list) else v) for k, v in r.items() if k not in ("level",)})


def lead_url(item: LedgerItem) -> str | None:
    m = _URL.match(item.source)
    return m.group(1) if m else None


def is_order_lead(item: LedgerItem) -> bool:
    """A supported claim from an official site or a court record archive, made by the research agent, that an order names a receiver or administrator."""
    return (item.kind == "lead" and item.made_by == "llm" and item.capacity == "receiver"
            and ("an official site" in item.source or "a court record archive" in item.source))


def is_archive_copy(item: LedgerItem) -> bool:
    return "a court record archive" in item.source


def run_research(a, leads: tuple[dict, ...], tools: Tools, agent: LLM | None, judge: LLM | None, today: str, budget: Budget | None = None) -> dict:
    """Ask the questions the analysis `a` raises. `a.ledger` is a scratch ledger: only the items the research added are kept."""
    budget = budget or Budget()
    questions = build_questions(a, leads)
    before = len(a.ledger.items)
    results = research(questions, tools, agent, judge, a.ledger, budget, today)
    a.ledger.add(kind="context", role="context", tier="none", source="Web research budget", query_id="research",
                 claim=f"Research used {budget.summary()}")
    return {
        "items": [item_row(i) for i in a.ledger.items[before:]],
        "questions": [{"id": r.question.id, "kind": r.question.kind, "text": r.question.text, "entities": list(r.question.entities),
                       "outcome": r.outcome, "reason": r.reason, "supported": r.supported, "rejected": r.rejected,
                       "searches": r.searches, "fetches": r.fetches, "queries": list(r.queries), "urls": list(r.urls)} for r in results],
        "sources": [{"url": s.url, "retrieved": s.retrieved, "sha256": s.sha256, "passage": s.passage} for r in results for s in r.sources],
        "budget": budget.summary(),
    }
