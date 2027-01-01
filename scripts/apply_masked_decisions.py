"""Write the masked-address review decisions back to the list. A dry run unless --write is given.

    uv run python scripts/apply_masked_decisions.py \
        --reviewed masked_addresses_reviewed.csv \
        --list /Users/rflagg/git-alt/who-owns-what/portfoliograph/data/masked_addresses.csv            # dry run
    ... --write                                                                                       # edit the list

--reviewed is the review file with decisions. Add a column `approved` and put `yes` on each row a person has checked: a MASK or
UNMASK is applied only then. KEEP MASKED rows are recorded either way (review_status `checked`, or `reviewed` when approved).
New and touched rows get kind, sources `masked_review`, snapshot_id `masked_review-<date>` and review_status (see
watchline/pr/masked_apply.py). The list is rewritten with its columns and line endings unchanged; review the diff in git.

Options:
  --date YYYY-MM-DD   the review date written to snapshot_id (default today)
  --seed STAGING.csv  a staging list (same columns): a new row starts as a copy of its row there, so the DOS count, basis, sources and
                      snapshot from the staging run are kept and `masked_review` is added
  --write             edit the list file (default: print the plan only)
"""

from __future__ import annotations

import argparse
import csv
import datetime
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from watchline.pr import masked_apply as ma  # noqa: E402


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reviewed", required=True, type=Path)
    ap.add_argument("--list", required=True, type=Path, dest="list_path")
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    ap.add_argument("--seed", type=Path)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)

    columns, rows, newline = ma.read_list(args.list_path)
    with args.reviewed.open(newline="", encoding="utf-8") as f:
        reviewed = list(csv.DictReader(f))
    seed = ma.read_list(args.seed)[1] if args.seed else None
    p = ma.plan(rows, reviewed, date=args.date, seed=seed)
    for line in ma.describe(p):
        print(line)
    n = {k: len(p.of(k)) for k in ("add", "remove", "fill", "skip")}
    print(f"\n{n['add']} to add, {n['remove']} to remove, {n['fill']} to record, {n['skip']} skipped")
    if not args.write:
        print("dry run: nothing written (use --write to edit the list)")
        return 0
    if not (n["add"] or n["remove"] or n["fill"]):
        print("nothing to change")
        return 0
    new = ma.apply_plan(rows, p, date=args.date)
    ma.write_list(args.list_path, columns, new, newline)
    print(f"wrote {len(new)} rows to {args.list_path} (was {len(rows)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
