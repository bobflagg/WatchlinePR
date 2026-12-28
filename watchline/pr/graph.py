"""The LangGraph app: analyze, research (only with --research), pause_check (asks the reviewer, one question at a time), finish, write_report, verify,
render_html.

The collectors, shares and rubric run inside `analyze` (see analysis.py), so the nodes are few and each is safe to
re-run: a resumed `pause_check` starts from its first line, recomputes the analysis from cached queries and asks the
next unanswered question. The graph state holds only JSON: ids, the stored answers and the final verdict.
`write_report` drafts the "why" sentences (Claude, or the evidence's own wording without an API key); `verify` checks
every sentence against the ledger; `render_html` writes report.html, ledger.json and verdict.json. Each of these three
rebuilds the same ledger from the cached analysis, so the ids in the state stay valid.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, TypedDict

from watchline.pr.analysis import Analysis, Decisions, Runners, analyze, cached_runners
from watchline.pr import report_facts, report_verify, report_writer
from watchline.pr.ledger import Ledger
from watchline.pr.pause_check import Pause, apply_answers, find_pauses, restore_answer, stored_answer
from watchline.pr.report_render import render_html as render_report
from watchline.pr.rubric import Verdict

Ask = Callable[[dict[str, Any]], Any]


class State(TypedDict, total=False):
    portfolio_id: str
    ad: str
    run_id: str
    out_dir: str
    leads: list[dict[str, str]]   # {"entity", "claim", "source"}: unverified claims about a name, from outside sources
    cluster: list[str]   # core building BBLs of one map cluster; empty or missing: the old whole-portfolio verdict
    answers: list[dict[str, Any]]
    research_on: bool    # --research was given
    research: dict[str, Any]   # what the research found (see research_run.py); stored once, replayed into every rebuilt ledger
    status: str          # "ready" once no question is left, "done" after finish
    verdict: dict[str, Any]
    files: list[str]
    draft: list[dict[str, Any]]
    writer: str          # "claude" or "ledger"
    writer_error: str    # why the model's text was not used, when it was not
    verified: list[dict[str, Any]]
    dropped: list[dict[str, Any]]


def decisions_from(answers: list[dict[str, Any]]) -> Decisions:
    merges = tuple(tuple(a["names"]) for a in answers if a["effect"] == "merge" and a["names"])
    orders = tuple((a["names"][0], a["names"][1]) for a in answers if a["effect"] == "count_order" and len(a["names"]) == 2)
    return Decisions(hdfc_llc_as_network=any(a["effect"] == "count_as_network" for a in answers), merges=merges, orders=orders)


def payload(pause: Pause, error: str | None = None) -> dict[str, Any]:
    """What the terminal shows: JSON-friendly, so it can go through interrupt()."""
    out = {
        "pause_id": pause.id, "trigger": pause.trigger, "question": pause.question,
        "evidence": list(pause.evidence_lines),
        "choices": [{"number": c.number, "label": c.label, "changes": c.changes} for c in pause.choices],
    }
    if error:
        out["error"] = error
    return out


def read_reply(reply: Any, pause: Pause) -> tuple[int, str] | str:
    """(choice number, note) from a reply, or a message saying what is wrong with it."""
    try:
        number = int(reply["number"] if isinstance(reply, dict) else reply)
    except (TypeError, ValueError, KeyError):
        return f"'{reply}' is not a choice number."
    if number not in {c.number for c in pause.choices}:
        return f"There is no choice {number}."
    return number, (reply.get("note", "") if isinstance(reply, dict) else "")


@dataclass
class Prepared:
    analysis: Analysis
    verdict: Verdict
    ledger: Ledger
    unconfirmed: list[dict[str, Any]]


def build_nodes(runners: Runners, ask: Ask, llm: report_writer.LLM | None = None, research=None) -> dict[str, Callable[[State], dict[str, Any]]]:
    """Node functions. `ask` is langgraph's interrupt in the real app and a stand-in in tests; `llm` writes the report text;
    `research` is (tools, agent, judge) for --research, or None."""
    runners = cached_runners(runners)

    def analysis_for(state: State) -> Analysis:
        return analyze(state["portfolio_id"], state["ad"], runners, decisions_from(state.get("answers", [])),
                       tuple(state.get("cluster") or ()) or None, tuple(state.get("leads") or ()),
                       research=tuple((state.get("research") or {}).get("items", ())))

    def prepare(state: State) -> Prepared:
        """Deterministic: the analysis, the reviewer's answers in the ledger, the final verdict and the 'couldn't confirm' items."""
        a = analysis_for(state)
        recorded = [restore_answer(rec, a.ledger) for rec in state.get("answers", [])]
        verdict = apply_answers(a.verdict, recorded)
        a.verdict = verdict
        return Prepared(a, verdict, a.ledger, report_facts.couldnt_confirm(a, a.ledger))

    def analyze_node(state: State) -> dict[str, Any]:
        a = analysis_for({**state, "answers": []})
        return {"status": "analyzed", "answers": state.get("answers", []),
                "verdict": {"label": a.verdict.label, "margin": a.verdict.margin, "level": a.verdict.level}}

    def research_node(state: State) -> dict[str, Any]:
        """Run the web research once and keep its ledger items in the state. A resumed run finds them there and searches nothing."""
        if not state.get("research_on") or state.get("research") or not state.get("cluster"):
            return {"research_on": bool(state.get("research_on"))}   # a node must write something; nothing to run
        if research is None:
            return {"research": {"items": [], "questions": [], "sources": [], "budget": "",
                                 "skipped": "research was requested but the search tool or the model is not set up"}}
        from watchline.pr.research_run import run_research

        a = analysis_for({**state, "answers": [], "research": {}})
        tools, agent, judge = research
        return {"research": run_research(a, tuple(state.get("leads") or ()), tools, agent, judge, datetime.now(timezone.utc).date().isoformat())}

    def pause_check(state: State) -> dict[str, Any]:
        answers = list(state.get("answers", []))
        a = analysis_for(state)
        answered = {x["key"] for x in answers}
        pending = [p for p in find_pauses(a.verdict, a.shares, a.resolved, a.ledger, a.levels) if p.key not in answered]
        if not pending:
            return {"status": "ready"}
        pause = pending[0]
        shown = payload(pause)
        while True:   # nothing before this loop changes anything: the node restarts here on resume
            reply = ask(shown)
            parsed = read_reply(reply, pause)
            if not isinstance(parsed, str):
                break
            shown = payload(pause, parsed)
        number, note = parsed
        answers.append(stored_answer(pause, number, note, datetime.now(timezone.utc).date().isoformat()))
        return {"answers": answers, "status": "asking"}

    def finish(state: State) -> dict[str, Any]:
        p = prepare(state)
        return {"status": "done", "verdict": asdict(p.verdict)}

    def write_report(state: State) -> dict[str, Any]:
        p = prepare(state)
        draft, writer, error = None, "ledger", ""
        if llm is not None:
            try:
                draft, writer = report_writer.draft(llm, p.ledger, p.verdict), "claude"
            except Exception as e:   # no network, a bad reply, a wrong model name: use the evidence's own wording, and say why
                draft, error = None, f"{type(e).__name__}: {str(e)[:300]}"
        return {"draft": draft if draft is not None else report_writer.deterministic(p.ledger, p.verdict), "writer": writer,
                "writer_error": error}

    def verify(state: State) -> dict[str, Any]:
        p = prepare(state)
        retry = (lambda s, problems: report_writer.rewrite(llm, s, problems, p.ledger, p.verdict)) if llm and state.get("writer") == "claude" else None
        result = report_verify.verify(state.get("draft", []) + p.unconfirmed, p.ledger, p.verdict, retry)
        kept = result.kept
        if not any(s["section"] == "reasons" for s in kept):   # nothing the checker accepted: use the evidence's own wording
            fallback = report_verify.verify(report_writer.deterministic(p.ledger, p.verdict), p.ledger, p.verdict)
            kept = kept + fallback.kept
        return {"verified": kept, "dropped": result.dropped}

    def render_html(state: State) -> dict[str, Any]:
        p = prepare(state)
        kept = state.get("verified", [])
        html = render_report(p.analysis, p.verdict, p.ledger, [s for s in kept if s["section"] == "reasons"],
                             [s for s in kept if s["section"] == "unconfirmed"], state.get("dropped", []))
        out = Path(state["out_dir"])
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.html").write_text(html)
        (out / "ledger.json").write_text(p.ledger.to_json() + "\n")
        (out / "verdict.json").write_text(json.dumps(asdict(p.verdict), indent=2) + "\n")
        files = ["report.html", "ledger.json", "verdict.json"]
        found = state.get("research") or {}
        if found.get("questions") or found.get("sources"):   # what was asked and which pages were used (no pages, no searched addresses)
            (out / "research").mkdir(exist_ok=True)
            (out / "research" / "questions.json").write_text(json.dumps(found.get("questions", []), indent=2) + "\n")
            (out / "research" / "sources.json").write_text(json.dumps(found.get("sources", []), indent=2) + "\n")
            files += ["research/questions.json", "research/sources.json"]
        return {"files": files, "verdict": asdict(p.verdict)}

    return {"analyze": analyze_node, "research": research_node, "pause_check": pause_check, "finish": finish, "write_report": write_report,
            "verify": verify, "render_html": render_html}


def route_after_pause(state: State) -> str:
    return "finish" if state.get("status") == "ready" else "pause_check"


def build_graph(runners: Runners, checkpointer, ask: Ask | None = None, llm: report_writer.LLM | None = None, research=None):
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    nodes = build_nodes(runners, ask or interrupt, llm, research)
    graph = StateGraph(State)
    for name, fn in nodes.items():
        graph.add_node(name, fn)
    graph.add_edge(START, "analyze")
    graph.add_edge("analyze", "research")
    graph.add_edge("research", "pause_check")
    graph.add_conditional_edges("pause_check", route_after_pause, {"pause_check": "pause_check", "finish": "finish"})
    graph.add_edge("finish", "write_report")
    graph.add_edge("write_report", "verify")
    graph.add_edge("verify", "render_html")
    graph.add_edge("render_html", END)
    return graph.compile(checkpointer=checkpointer)
