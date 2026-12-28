"""Read-only look at the Watchline build database: which tables exist and how many rows hold provenance.

Usage (from the project root; WATCHLINE_DATABASE_URL in .env must point at the build you want, now watchline_build):
    uv run python scripts/probe_watchline.py

Prints table names, edge-type counts, row counts of the provenance tables and the columns of the company table.
Never prints credentials. Cannot write: the connection is read-only.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from watchline.pr import connect, queries  # noqa: E402

PROVENANCE = ["watchline_deed_nodes", "watchline_curated_nodes", "watchline_company_nodes", "watchline_splink_nodes"]


def q(text: str) -> queries.Query:
    return queries.Query("probe", text)


def main() -> int:
    connect.load_env()
    run = connect.postgres_runner("WATCHLINE_DATABASE_URL")
    print("database:", run(q("SELECT current_database() AS db"), {})[0]["db"])
    tables = [r["table_name"] for r in run(q(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
        "AND table_name ~ '^(watchline|wow|landlords)' ORDER BY 1"), {})]
    print("tables:", ", ".join(tables))
    for name in ("watchline_edges", "wow_edges"):
        if name in tables:
            rows = run(q(f"SELECT edge_type, count(*) AS n, min(weight) AS min_w, max(weight) AS max_w FROM {name} GROUP BY 1 ORDER BY 2 DESC"), {})
            print(f"\n{name}:")
            for r in rows:
                print(f"  {r['edge_type']}: {r['n']} (weight {r['min_w']} to {r['max_w']})")
    print("\nprovenance tables:")
    for name in PROVENANCE:
        if name in tables:
            n = run(q(f"SELECT count(*) AS n FROM {name}"), {})[0]["n"]
            cols = [r["column_name"] for r in run(q(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                "AND table_name = %(t)s ORDER BY ordinal_position"), {"t": name})]
            print(f"  {name}: {n} rows; columns: {', '.join(cols)}")
        else:
            print(f"  {name}: missing")
    if "watchline_company_nodes" in tables:
        print("\nfirst 3 rows of watchline_company_nodes:")
        for r in run(q("SELECT * FROM watchline_company_nodes LIMIT 3"), {}):
            print(" ", dict(r))
    if "watchline_splink_nodes" in tables:
        print("\nwatchline_splink_nodes: owners with the most nodes, and one sample owner (names only, no addresses):")
        for r in run(q("SELECT owner_id, count(DISTINCT nodeid) AS nodes, count(*) AS rows FROM watchline_splink_nodes "
                       "GROUP BY 1 ORDER BY 2 DESC LIMIT 3"), {}):
            print(" ", dict(r))
        for r in run(q("SELECT owner_id, nodeid, record_id, name, bbls FROM watchline_splink_nodes "
                       "WHERE owner_id = (SELECT owner_id FROM watchline_splink_nodes GROUP BY 1 HAVING count(DISTINCT nodeid) = 2 LIMIT 1) "
                       "ORDER BY nodeid LIMIT 6"), {}):
            print(" ", dict(r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
