"""Pre-fill the decision and reason columns of the masked-address review file. Read-only.

    uv run python scripts/review_masked_addresses.py --in masked_addresses_review.csv --out masked_addresses_reviewed.csv

Takes the rows in the REVIEW and "REVIEW: possibly over-masked" buckets, reads who sits at each address in HPD, runs a few web
searches, asks a model for a decision and keeps any MASK or UNMASK only when HPD and a cited web source back it (see
watchline/pr/masked_review.py). Everything else is UNSURE or the status quo. A person should check every MASK and UNMASK.
The list columns that the triage copies into the review file (kind, DOS process-address entities, HPD agent registrations,
basis) go into the prompt as official records. 1,000 or more DOS process-address entities settle a row without a search or a model call
(KEEP MASKED for a masked row, MASK for a proposed one, which a person still approves). Approved decisions are written to the list by apply_masked_decisions.py.
Needs JUSTFIX_DATABASE_URL in .env; TAVILY_API_KEY and ANTHROPIC_API_KEY are optional (without them the run fills the HPD
signals and answers UNSURE). The model comes from JUDGE_MODEL, or the report writer's default.

Options:
  --bucket NAME    review this bucket instead of the two REVIEW ones (repeatable); for calibration on rows whose answer is
                   known, e.g. --bucket "REVIEW: partly masked" --bucket "HOLD (one operator?)"
  --min-nodes N    only rows with at least N landlord nodes in the graph (few nodes means little effect either way)
  --address TEXT   only rows whose address contains TEXT
  --limit N        stop after N rows
  --redo           also redo rows that already have a decision
  --signals-only   skip the web and the model
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from watchline.pr import connect  # noqa: E402
from watchline.pr.masked_review import DEFAULT_BUCKETS, Deps, bucket_tally, review_file
from watchline.pr.masked_triage import BUCKETS  # noqa: E402
from watchline.pr.research_tools import claude_llm, model_name, tavily_tools  # noqa: E402


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", dest="src", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--bucket", action="append", choices=BUCKETS)
    ap.add_argument("--min-nodes", type=int, default=0)
    ap.add_argument("--address")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--signals-only", action="store_true")
    args = ap.parse_args(argv)

    buckets = tuple(args.bucket) if args.bucket else DEFAULT_BUCKETS
    connect.load_env()
    run_sql = connect.postgres_runner("JUSTFIX_DATABASE_URL")
    tools = None if args.signals_only else tavily_tools()
    llm = None
    if not args.signals_only and os.environ.get("ANTHROPIC_API_KEY"):
        llm = claude_llm(model_name(os.environ.get("JUDGE_MODEL")), 1500)
    print(f"web search: {'on' if tools else 'off'}; model: {'on' if llm else 'off'}")
    try:
        counts = review_file(args.src, args.out, Deps(run_sql, tools, llm), only=args.address, limit=args.limit, buckets=buckets, min_nodes=args.min_nodes,
                             skip_done=not args.redo, progress=print)
    finally:
        getattr(run_sql, "close", lambda: None)()
    if not counts:
        print(f"0 rows matched. Buckets reviewed: {', '.join(buckets)}"
              + (f"; address contains '{args.address}'" if args.address else "")
              + ("" if args.redo else "; rows with a decision are skipped (use --redo)") + ".")
        print("Rows in the file by bucket: " + "; ".join(f"{b or '(none)'} {n}" for b, n in bucket_tally(args.src).items()))
    for decision, n in Counter(counts).most_common():
        print(f"{decision:<14}{n}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
