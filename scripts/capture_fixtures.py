"""Capture test-case fixtures from the live databases (read-only).

Usage (from the project root; needs .env with the Neo4j and Postgres variables):
    uv run python scripts/capture_fixtures.py                  # new cases only (missing fixtures)
    uv run python scripts/capture_fixtures.py --check          # compare live data with every stored fixture
    uv run python scripts/capture_fixtures.py --update         # add the deeds, hpd, hubs, ACRIS and provenance sections to stored fixtures
    uv run python scripts/capture_fixtures.py case1_40068-1    # capture the named case(s), skipping stored ones
    uv run python scripts/capture_fixtures.py --overwrite NAME # replace a stored fixture (loses its hand-checked "expect")

New fixtures get an "expect" computed from the capture: review it by hand before trusting a test on it.
Writes only under tests/fixtures/. Never prints credentials.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from watchline.pr import connect, fixtures  # noqa: E402

OUT = ROOT / "tests" / "fixtures"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("names", nargs="*", help="case names (default: all cases)")
    parser.add_argument("--check", action="store_true", help="compare live data with stored fixtures; write nothing")
    parser.add_argument("--update", action="store_true", help="add missing sections (deeds, hpd, hubs, acris_docs, acris_parties, prov_deeds, prov_curated) to stored fixtures; nothing else changes")
    parser.add_argument("--overwrite", action="store_true", help="replace fixtures that already exist")
    args = parser.parse_args(argv)

    names = args.names or list(fixtures.CASES)
    unknown = [n for n in names if n not in fixtures.CASES]
    if unknown:
        parser.error(f"unknown case(s): {', '.join(unknown)}; choose from {', '.join(fixtures.CASES)}")

    connect.load_env()
    run_cypher = connect.neo4j_runner()
    run_sql = connect.postgres_runner("JUSTFIX_DATABASE_URL")
    run_watchline_sql = connect.postgres_runner("WATCHLINE_DATABASE_URL")
    exit_code = 0
    try:
        OUT.mkdir(parents=True, exist_ok=True)
        for name in names:
            portfolio_id, ad = fixtures.CASES[name]
            path = OUT / f"{name}.json"
            captured = fixtures.capture(portfolio_id, ad, run_cypher, run_sql, run_watchline_sql)
            if args.check:
                if not path.exists():
                    print(f"{name}: no stored fixture")
                    continue
                diffs = fixtures.differences(json.loads(path.read_text()), captured)
                print(f"{name}: " + ("matches" if not diffs else f"{len(diffs)} difference(s)"))
                for line in diffs:
                    print("   ", line)
                exit_code = exit_code or (1 if diffs else 0)
                continue
            if args.update:
                if not path.exists():
                    print(f"{name}: no stored fixture to update")
                    continue
                stored = json.loads(path.read_text())
                added = fixtures.merge_missing(stored, captured)
                if added:
                    path.write_text(json.dumps(stored, indent=1) + "\n")
                print(f"{name}: " + (f"added {', '.join(added)}" if added else "already up to date"))
                continue
            if path.exists() and not args.overwrite:
                print(f"{name}: fixture exists, skipped (use --check to compare, --overwrite to replace)")
                continue
            path.write_text(json.dumps(captured, indent=1) + "\n")
            e = captured["expect"]
            print(
                f"{name}: wrote {path.relative_to(ROOT)}  lots={e['lots']} landlords={e['landlords']} "
                f"edges={e['edges']} in_ad={len(e['in_ad'])} (review 'expect' by hand)"
            )
    finally:
        run_cypher.close()
        run_sql.close()
        run_watchline_sql.close()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
