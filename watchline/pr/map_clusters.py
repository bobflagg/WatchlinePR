"""Read a cluster's portfolio and core buildings from the map's output file (AD86/output/ad86.json)."""

from __future__ import annotations

import json
from pathlib import Path


class MapError(ValueError):
    pass


def load_cluster(path: Path | str, ad: str | int, cluster_id: str) -> tuple[str, tuple[str, ...]]:
    """(portfolio id, core BBLs) of a cluster such as "40068-1 (a)" or "10594-1" in one Assembly District."""
    data = json.loads(Path(path).read_text())
    clusters = data.get("districts", {}).get(str(ad))
    if clusters is None:
        raise MapError(f"{path} has no Assembly District {ad} (it has: {', '.join(data.get('districts', {})) or 'none'})")
    cluster = clusters.get(cluster_id)
    if cluster is None:
        raise MapError(f"no cluster '{cluster_id}' in AD {ad}; clusters: {', '.join(clusters)}")
    return cluster["portfolio"], tuple(str(b) for b in cluster["core"])


def cluster_ids(path: Path | str, ad: str | int) -> list[str]:
    data = json.loads(Path(path).read_text())
    return list(data.get("districts", {}).get(str(ad), {}))
