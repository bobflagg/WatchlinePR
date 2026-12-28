import json
from pathlib import Path

import pytest

from tests.fakes import fake_cypher, fake_sql, load_fixture
from watchline.pr import fixtures

CASES = [
    "case1_40068-1", "case2_12250-1", "case3_67848-1", "case4_73276-1",
    "case5_9201-1", "case6_55513-1", "case7_53561-1", "case8_51746-1",
]


@pytest.mark.parametrize("name", CASES)
def test_capture_reproduces_stored_fixture(name):
    stored = load_fixture(name)
    captured = fixtures.capture(stored["portfolio_id"], stored["ad"], fake_cypher(stored), fake_sql(stored))
    assert fixtures.differences(stored, captured) == []
    assert captured["expect"] == stored["expect"]
    assert json.loads(json.dumps(captured)) == captured


def test_differences_reports_changes():
    stored = load_fixture("case4_73276-1")
    live = json.loads(json.dumps(stored))
    live["lots"][0]["unitsRes"] = 99
    live["pluto"] = live["pluto"][:-1]
    live["edges"][0]["weight"] = 1.0
    out = fixtures.differences(stored, live)
    assert any(line.startswith("lots:") and "changed" in line for line in out)
    assert any(line.startswith("pluto:") and "not in the live data" in line for line in out)
    assert any(line.startswith("edges:") and "changed" in line for line in out)


def test_case_names_are_the_fixture_file_names():
    assert set(CASES) <= set(fixtures.CASES)
    for name in CASES:
        assert (Path(__file__).parent / "fixtures" / f"{name}.json").exists()
