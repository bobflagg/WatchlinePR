"""Write the report's "why" sentences. The verdict and its detail come from the rubric, not from here.

With a language model (Claude Sonnet) the writer drafts 3 to 6 short sentences, each citing ledger ids, in the voice of
the `report-style` skill. Without one (no API key, or --no-llm) it uses the claims of the evidence the verdict rests on,
word for word. Either way the verifier checks every sentence afterwards.
"""

from __future__ import annotations

import json
import os
import re
from typing import Callable

from watchline.pr.ledger import Ledger, LedgerItem
from watchline.pr.rubric import Verdict

LLM = Callable[[str, str], str]          # (system prompt, user prompt) -> text
MODEL = "claude-sonnet-5-5"
MAX_SENTENCES = 6
MAX_ITEMS_SHOWN = 70

SYSTEM = """You write the "why" section of a short report for tenant organizers and a legislator's staff about one landlord portfolio in one Assembly District.

Rules:
- Plain language, short sentences (under 30 words). Say "owner company", not "grantee". No jargon.
- Write 3 to 6 sentences. Each one states one fact and cites the evidence ids it rests on, like ["E041"].
- Use only the evidence lines you are given. Use names exactly as they appear there. Do not add facts, numbers or names that are not in the cited lines.
- Hedge: "appears", "is registered as", "according to HPD". Never say "owns" or "owned by" (say "owner on record" or "holds the latest deed"). Shared management, loans and deeds show operation or joint dealing, not common ownership.
- Say what is inside the district (the lines marked IN DISTRICT) and keep buildings outside it out of the counts.
- Leave lenders and banks out of the sentences; say only who the borrowers are and what they share.
- No opinions about guilt, motives or morality. Use names and addresses only as the evidence gives them.
- Do not state the verdict itself; it is shown separately. Do not contradict it.
Return only a JSON array: [{"text": "...", "cites": ["E041", "E043"]}]"""


def candidate_items(ledger: Ledger, verdict: Verdict) -> list[LedgerItem]:
    first = [ledger.get(i) for i in verdict.reasons]
    core = set(verdict.core)
    if core:   # a cluster: only the evidence its level rests on, so nothing here describes the district or the whole portfolio
        ids = list(dict.fromkeys([*verdict.reasons, *(i for _, ids in verdict.clauses for i in ids)]))
        return [ledger.get(i) for i in ids][:MAX_ITEMS_SHOWN]
    rest = [i for i in ledger.items if i.id not in set(verdict.reasons) and i.kind in ("share", "acris_link", "graph_edge", "address_hub", "merge", "human_answer", "hpd_role", "owner_type")
            and (i.tier in ("strong", "medium", "negative") or i.kind in ("share", "human_answer", "merge"))]
    return (first + rest)[:MAX_ITEMS_SHOWN]


def evidence_lines(items: list[LedgerItem]) -> str:
    return "\n".join(f"{i.id} [{i.role}, {i.tier}{', IN DISTRICT' if i.in_ad else ''}] {i.claim}" for i in items)


def deterministic(ledger: Ledger, verdict: Verdict) -> list[dict]:
    """The claims of the evidence behind the verdict, shares first, as they are."""
    if verdict.clauses:   # a cluster: one sentence per link, about the core buildings only
        return [{"id": f"S{n}", "section": "reasons", "text": text, "cites": list(ids[:3]), "origin": "ledger"}
                for n, (text, ids) in enumerate(verdict.clauses[:MAX_SENTENCES], 1)]
    items = [ledger.get(i) for i in verdict.reasons]
    items.sort(key=lambda i: (i.kind != "share", i.kind != "hpd_role"))
    out, seen = [], set()
    for i in items:
        if i.claim in seen:
            continue
        seen.add(i.claim)
        out.append({"id": f"S{len(out) + 1}", "section": "reasons", "text": i.claim, "cites": [i.id], "origin": "ledger"})
        if len(out) == MAX_SENTENCES:
            break
    return out


def _json(text: str):
    start = min((i for i in (text.find("["), text.find("{")) if i >= 0), default=-1)
    end = max(text.rfind("]"), text.rfind("}"))
    if start < 0 or end < start:
        raise ValueError("the model did not return JSON")
    return json.loads(text[start:end + 1])


def draft(llm: LLM, ledger: Ledger, verdict: Verdict) -> list[dict]:
    scope = (f"This report is about {len(verdict.core)} nearby buildings only. Write about those buildings; never give district or "
             f"portfolio totals, and do not mention other buildings.\n\n") if verdict.core else ""
    user = (f"{scope}Verdict (shown separately; do not restate): {verdict.label}. {verdict.detail}\n\n"
            f"Evidence lines:\n{evidence_lines(candidate_items(ledger, verdict))}\n\nWrite the sentences now.")
    rows = _json(llm(SYSTEM, user))
    out = []
    for r in rows[:MAX_SENTENCES + 2]:
        out.append({"id": f"S{len(out) + 1}", "section": "reasons", "text": str(r.get("text", "")).strip(),
                    "cites": [str(c) for c in r.get("cites", [])], "origin": "llm"})
    return out


def rewrite(llm: LLM, sentence: dict, problems: list[str], ledger: Ledger, verdict: Verdict) -> dict:
    """One second try for a sentence the verifier rejected."""
    user = (f"This sentence was rejected: {sentence['text']!r} (cites {sentence['cites']}).\nProblems:\n- " + "\n- ".join(problems)
            + f"\n\nEvidence lines:\n{evidence_lines(candidate_items(ledger, verdict))}\n\n"
            'Rewrite it so every name, number and claim comes from the cited lines. Return only JSON: {"text": "...", "cites": ["E001"]}')
    row = _json(llm(SYSTEM, user))
    if isinstance(row, list):          # the model sometimes wraps the one sentence in a list
        row = row[0] if row else {}
    return {**sentence, "text": str(row.get("text", "")).strip(), "cites": [str(c) for c in row.get("cites", [])], "origin": "llm-retry"}


def anthropic_llm(model: str = MODEL) -> LLM | None:
    """A Claude client, or None when there is no API key (the report then uses the evidence's own wording)."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    import anthropic

    client = anthropic.Anthropic()

    def call(system: str, user: str) -> str:
        msg = client.messages.create(model=model, max_tokens=1500, system=system, messages=[{"role": "user", "content": user}])
        return "".join(block.text for block in msg.content if getattr(block, "type", "") == "text")

    return call
