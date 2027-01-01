"""Write candidate masked addresses from DOS process-address counts to a staging list. Read-only on the database.

    uv run python scripts/dos_candidates.py --out-dir staging [--min-entities 20]

Writes <out-dir>/masked_addresses.csv in the layout of the who-owns-what list (match=building, kind=unknown, sources
dos_process, review_status unreviewed), so it can be given to the triage as --data-dir. Needs JUSTFIX_DATABASE_URL in .env.
The query runs through 4 million rows and takes a few minutes; the session has no statement timeout.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from watchline.pr import connect, dos_candidates  # noqa: E402


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--min-entities", type=int, default=20)
    args = ap.parse_args(argv)

    import psycopg
    from psycopg.rows import dict_row

    connect.load_env()
    conn = psycopg.connect(connect._env("JUSTFIX_DATABASE_URL"),
                           options="-c default_transaction_read_only=on -c statement_timeout=0", row_factory=dict_row)
    conn.read_only = True

    def run_sql(query, params):
        with conn.cursor() as cur:
            cur.execute(query.text, params)
            rows = cur.fetchall()
        conn.rollback()
        return rows

    try:
        rows, counts = dos_candidates.candidates(run_sql, min_entities=args.min_entities,
                                                 snapshot=f"dos_active_corporations-{datetime.date.today().isoformat()}")
    finally:
        conn.close()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out_dir / "masked_addresses.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(dos_candidates.LIST_COLUMNS), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"{counts['dos_hubs']} addresses with {args.min_entities}+ entities; {counts['in_hpd']} also in HPD business addresses")
    print(f"wrote {len(rows)} rows to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
