"""List the level of every cluster in the map's output file (no pauses, no research, no report). Read-only.

    uv run python scripts/scan_clusters.py /Users/rflagg/code/AD86/output/ad86.json 86
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from watchline.pr import connect  # noqa: E402
from watchline.pr.analysis import Runners, analyze  # noqa: E402
from watchline.pr.map_clusters import cluster_ids, load_cluster  # noqa: E402
from watchline.pr.research_questions import build_questions  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    path, ad = argv
    connect.load_env()
    runners = Runners(connect.neo4j_runner(), connect.postgres_runner("JUSTFIX_DATABASE_URL"), connect.postgres_runner("WATCHLINE_DATABASE_URL"))
    print(f"{'cluster':<16}{'level':<7}{'core':<6}{'questions':<11}label")
    try:
        for cid in cluster_ids(path, ad):
            portfolio, core = load_cluster(path, ad, cid)
            try:
                a = analyze(portfolio, ad, runners, cluster=core)
                lv = a.levels
                print(f"{cid:<16}{lv.level if lv.level else '-':<7}{len(core):<6}{len(build_questions(a)):<11}{lv.label}")
            except Exception as e:   # one bad cluster does not stop the scan
                print(f"{cid:<16}{'?':<7}{len(core):<6}{'':<11}failed: {type(e).__name__}: {str(e)[:80]}")
    finally:
        for run in (runners.cypher, runners.sql, runners.watchline):
            getattr(run, "close", lambda: None)()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
