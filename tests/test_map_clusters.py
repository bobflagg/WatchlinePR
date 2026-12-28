import json

import pytest

from watchline.pr.map_clusters import MapError, cluster_ids, load_cluster


def make(tmp_path):
    p = tmp_path / "ad86.json"
    p.write_text(json.dumps({"format": 2, "districts": {"86": {
        "40068-1 (a)": {"portfolio": "40068-1", "core": ["2030310034", "2031450028", "2031580015"]},
        "10594-1": {"portfolio": "10594-1", "core": ["2031980020", "2031990001", "2032180064"]}}}}))
    return p


def test_a_cluster_gives_its_portfolio_and_core(tmp_path):
    mapfile = make(tmp_path)
    assert load_cluster(mapfile, 86, "40068-1 (a)") == ("40068-1", ("2030310034", "2031450028", "2031580015"))
    assert load_cluster(mapfile, "86", "10594-1")[0] == "10594-1"
    assert cluster_ids(mapfile, 86) == ["40068-1 (a)", "10594-1"]


def test_unknown_district_or_cluster_names_what_exists(tmp_path):
    mapfile = make(tmp_path)
    with pytest.raises(MapError, match="has: 86|it has: 86"):
        load_cluster(mapfile, 87, "x")
    with pytest.raises(MapError, match="10594-1"):
        load_cluster(mapfile, 86, "nope")
