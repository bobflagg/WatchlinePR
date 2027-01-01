"""Triage the masked-address lists of the Watchline build into a review file. Read-only.

    uv run python scripts/triage_masked_addresses.py \
        --data-dir /Users/rflagg/git-alt/who-owns-what/portfoliograph/data \
        --out masked_addresses_review.csv

Reads masked_addresses.csv (the one list) from --data-dir, scans HPD for addresses with many
officer surnames that it does not cover, and puts every address in a bucket (see watchline/pr/masked_triage.py).
Needs JUSTFIX_DATABASE_URL and the NEO4J_* variables in .env. Nothing is written except the output CSV.

Options:
  --min-buildings N   candidate scan: addresses with at least N HPD buildings (default 10)
  --min-surnames N    candidate scan: at least N officer/owner surnames (default 20)
  --extra "ADDRESS|ZIP"   add an address to the review (repeatable)
  --propose           treat the rows of the list as proposals, not masks in force (a staging list for a rebuild): they get the
                             strict candidate rules, and a MASK needs evidence
  --keep-decisions OLD.csv   copy decision and reason columns from an earlier output
  --skip-decided REVIEWED.csv   leave out addresses that already have a settled decision there (UNSURE and blank
                             do not count), e.g. masked_addresses_reviewed.csv
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from watchline.pr import connect  # noqa: E402
from watchline.pr.masked_triage import (  # noqa: E402
    BUCKETS,
    Row,
    carry_decisions,
    read_lists,
    run_triage,
    skip_decided,
    write_csv,
)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--min-buildings", type=int, default=10)
    ap.add_argument("--min-surnames", type=int, default=20)
    ap.add_argument("--extra", action="append", default=[])
    ap.add_argument("--propose", action="store_true")
    ap.add_argument("--keep-decisions", type=Path)
    ap.add_argument("--skip-decided", type=Path)
    args = ap.parse_args(argv)

    extras = []
    for e in args.extra:
        address, _, zip_code = e.partition("|")
        extras.append(Row("candidate", "added by hand", address.strip(), zip_code.strip(), "", "added with --extra"))

    connect.load_env()
    run_sql = connect.postgres_runner("JUSTFIX_DATABASE_URL")
    run_cypher = connect.neo4j_runner()
    try:
        rows = run_triage(read_lists(args.data_dir, as_candidates=args.propose), run_sql, run_cypher, min_buildings=args.min_buildings,
                          min_surnames=args.min_surnames, extras=extras)
    finally:
        for run in (run_sql, run_cypher):
            getattr(run, "close", lambda: None)()
    if args.keep_decisions:
        print(f"carried over {carry_decisions(rows, args.keep_decisions)} decisions from {args.keep_decisions}")
    if args.skip_decided:
        rows, dropped = skip_decided(rows, args.skip_decided)
        print(f"skipped {dropped} rows with a settled decision in {args.skip_decided}")
    write_csv(rows, args.out)
    counts = Counter((r["status"], r["bucket"]) for r in rows)
    for status in ("existing", "candidate"):
        for bucket in BUCKETS:
            if counts[(status, bucket)]:
                print(f"{status:<10}{bucket:<32}{counts[(status, bucket)]}")
    print(f"wrote {len(rows)} rows to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
