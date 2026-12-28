"""Command line: uv run python -m watchline.pr PORTFOLIO_ID AD [--out DIR] [--resume RUN_ID]

Runs the review for one Watchline portfolio in one Assembly District, asking you at the terminal when a pause fires.
A run that is interrupted can be resumed with --resume RUN_ID (checkpoints are in runs/checkpoints.sqlite).
"""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

from watchline.pr import connect
from watchline.pr.analysis import Runners
from watchline.pr.graph import build_graph
from watchline.pr.report_writer import anthropic_llm
from watchline.pr.terminal import ask_terminal

RUNS = Path("runs")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="watchline.pr", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("portfolio_id", help="Watchline portfolio id, for example 53561-1; with --map-file, a cluster id such as '40068-1 (a)'")
    parser.add_argument("ad", help="Assembly District number, for example 86")
    parser.add_argument("--out", type=Path, help="output folder (default runs/<portfolio>-ad<ad>-<run id>)")
    parser.add_argument("--cluster", help="core building BBLs of one map cluster, comma separated (2 or more district lots); gives a level, not a portfolio verdict")
    parser.add_argument("--map-file", type=Path, metavar="ad86.json",
                        help="the map's output file; PORTFOLIO_ID is then a cluster id and its core buildings are used")
    parser.add_argument("--lead", action="append", default=[], metavar="NAME|CLAIM|SOURCE",
                        help="an unverified claim about a name (for example a receiver from a docket seen elsewhere); repeatable; a lead, never evidence")
    parser.add_argument("--research", action="store_true",
                        help="after the analysis, search public sources for who the people and companies on the links are (needs TAVILY_API_KEY and ANTHROPIC_API_KEY; "
                             "a budget of 12 searches, 20 fetches and 300,000 tokens); only for a cluster")
    parser.add_argument("--no-llm", action="store_true", help="write the report from the evidence's own wording (no API call)")
    parser.add_argument("--resume", metavar="RUN_ID", help="resume a run that stopped at a question")
    args = parser.parse_args(argv)
    if args.map_file:
        from watchline.pr.map_clusters import MapError, load_cluster

        try:
            portfolio, core = load_cluster(args.map_file, args.ad, args.portfolio_id)
        except (MapError, OSError, ValueError) as e:
            parser.error(str(e))
        label = args.portfolio_id.replace(" ", "").replace("(", "").replace(")", "")
        args.portfolio_id, args.cluster, args.run_label = portfolio, ",".join(core), label
    else:
        args.run_label = args.portfolio_id

    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.types import Command

    connect.load_env()
    runners = Runners(connect.neo4j_runner(), connect.postgres_runner("JUSTFIX_DATABASE_URL"),
                      connect.postgres_runner("WATCHLINE_DATABASE_URL"))
    RUNS.mkdir(exist_ok=True)
    run_id = args.resume or uuid.uuid4().hex[:8]
    out = args.out or RUNS / f"{args.run_label}-ad{args.ad}-{run_id}"
    config = {"configurable": {"thread_id": run_id}}
    try:
        with SqliteSaver.from_conn_string(str(RUNS / "checkpoints.sqlite")) as checkpointer:
            llm = None if args.no_llm else anthropic_llm()
            if llm is None:
                print('Writing the report from the evidence\'s own wording (no ANTHROPIC_API_KEY, or --no-llm).')
            backend = None
            if args.research:
                from watchline.pr.research_tools import research_models, tavily_tools

                tools, (agent, judge) = tavily_tools(), research_models()
                backend = (tools, agent, judge) if tools and agent else None
                if backend is None:
                    print("Research skipped: it needs TAVILY_API_KEY and ANTHROPIC_API_KEY in .env.")
                elif not args.cluster:
                    print("Research skipped: it works on a map cluster (use --map-file or --cluster).")
            graph = build_graph(runners, checkpointer, llm=llm, research=backend)
            if args.resume:
                result = _resume_value(graph, config)
            else:
                print(f"Run {run_id}: portfolio {args.portfolio_id}, Assembly District {args.ad}")
                result = graph.invoke({"portfolio_id": args.portfolio_id, "ad": str(args.ad), "run_id": run_id,
                                       "out_dir": str(out), "answers": [], "research_on": bool(args.research),
                                       "leads": [dict(zip(("entity", "claim", "source"), (x.strip() for x in l.split("|", 2)))) for l in args.lead if l.count("|") == 2],
                                       "cluster": [b.strip() for b in (args.cluster or "").split(",") if b.strip()]}, config)
            while result.get("__interrupt__"):
                reply = ask_terminal(result["__interrupt__"][0].value)
                result = graph.invoke(Command(resume=reply), config)
    finally:
        for run in (runners.cypher, runners.sql, runners.watchline):
            getattr(run, "close", lambda: None)()
    verdict = result["verdict"]
    if result.get("writer") == "claude":
        print(f"Report text: written by Claude; {len(result.get('dropped', []))} sentence(s) removed by the checker.")
    else:
        print("Report text: the evidence's own wording." + (f" Claude was not used because of: {result['writer_error']}" if result.get("writer_error") else ""))
    print(f"\n{'Level' if verdict.get('level') else 'Verdict'}: {verdict['label']}\n{verdict['detail']}\nWrote {out}/report.html, ledger.json and verdict.json")
    return 0


def _resume_value(graph, config):
    """Show the question a stopped run was waiting on, by asking the graph for its pending interrupt."""
    snapshot = graph.get_state(config)
    pending = [i for task in snapshot.tasks for i in task.interrupts]
    if not pending:
        raise SystemExit("That run has nothing waiting for an answer.")
    return {"__interrupt__": pending}


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
