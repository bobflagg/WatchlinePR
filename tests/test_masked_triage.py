import csv

from watchline.pr import masked_triage as mt
from watchline.pr.masked_triage import Row, Thresholds, classify, graph_prefix, hpd_key, parse


def test_graph_prefix_handles_the_list_spellings():
    assert graph_prefix("244 WEST 54 STREET 702") == "244 WEST 54"
    assert graph_prefix("38 15 149TH ST") == "38-15 149"
    assert graph_prefix("87-14 116 STREET") == "87-14 116"
    assert graph_prefix("ONE UNION SQUARE WEST") == "1 UNION"
    assert graph_prefix("909 THIRD AVENUE 11 FL") == "909 THIRD"
    assert graph_prefix("1702 EAST FIFTH ST") == "1702 EAST FIFTH"
    assert graph_prefix("122 E 42ND ST") == "122 EAST 42"
    assert graph_prefix("5804A TYNDALL AVE") == "5804A TYNDALL"


def test_hpd_key_matches_the_sql_key_for_the_same_building():
    assert hpd_key("43 10 11TH ST") == "4310|11|S"
    assert hpd_key("87-14 116 STREET") == "8714|116|S"
    assert hpd_key("244 WEST 54 STREET 702") == "244|WEST|54"
    assert hpd_key("909 THIRD AVE") == "909|THIRD|"
    assert hpd_key("1049 EAST 15TH ST") == "1049|EAST|15"
    assert hpd_key("1702 EAST FIFTH ST") == "1702|EAST|F"
    assert hpd_key("ONE UNION SQUARE WEST") == "1|UNION|"


def test_parse_keeps_a_house_number_hyphen_only_when_there_is_one():
    assert parse("244 5 AVE").house == "244"
    assert parse("109 15 14TH AVE").house == "109-15"


def test_masked_row_with_many_groups_is_kept():
    bucket, _, groups = classify("existing", nodes=141, portfolios=141, masked=141, groups=None, officers=277)
    assert (bucket, groups) == ("KEEP MASKED", 141)


def test_masked_row_with_few_groups_goes_to_review_as_possibly_over_masked():
    bucket, why, groups = classify("existing", nodes=6, portfolios=4, masked=6, groups=None, officers=6)
    assert bucket == "REVIEW: possibly over-masked" and groups == 4 and "4 independent groups" in why


def test_partly_masked_row_is_flagged_even_with_many_groups():
    assert classify("existing", nodes=64, portfolios=45, masked=52, groups=None, officers=56)[0] == "REVIEW: partly masked"


def test_a_row_with_no_graph_nodes_has_no_effect():
    assert classify("existing", 0, 0, 0, None, None)[0] == "NO EFFECT"


def test_candidate_is_auto_masked_only_on_strong_signals():
    assert classify("candidate", nodes=35, portfolios=1, masked=0, groups=35, officers=37)[0] == "AUTO MASK (strict)"
    # many groups but few surnames: not strict enough
    assert classify("candidate", nodes=20, portfolios=1, masked=0, groups=20, officers=12)[0] == "REVIEW"
    # many surnames but the nodes join up into few groups
    assert classify("candidate", nodes=20, portfolios=1, masked=0, groups=8, officers=30)[0] == "REVIEW"
    assert classify("candidate", nodes=20, portfolios=1, masked=0, groups=8, officers=30,
                    t=Thresholds(auto_groups=8, auto_ratio=0.4))[0] == "AUTO MASK (strict)"


def test_candidate_that_looks_like_one_operator_is_held():
    assert classify("candidate", nodes=4, portfolios=1, masked=0, groups=4, officers=4)[0] == "HOLD (one operator?)"
    assert classify("candidate", nodes=2, portfolios=1, masked=0, groups=2, officers=23)[0] == "HOLD (one operator?)"


def test_candidate_without_hpd_stats_is_never_auto_masked():
    assert classify("candidate", nodes=30, portfolios=1, masked=0, groups=30, officers=None)[0] == "REVIEW"


LIST_HEADER = ("address,zip,city_state,match,kind,note,basis,dos_process_entities,hpd_agent_registrations,"
               "sources,snapshot_id,review_status\n")


def _lists(tmp_path):
    (tmp_path / "masked_addresses.csv").write_text(
        LIST_HEADER
        + "244 WEST 54 STREET 702,,,suite,,,,,,,,\n"
        + "50 WEST 17TH ST,10011,,building,management_office,,,,,,,\n"
        + "178 WALWORTH STREET,11205,,,,spelling,,,,,,\n")
    return tmp_path


def test_read_lists_labels_the_origin_of_each_row(tmp_path):
    rows = mt.read_lists(_lists(tmp_path))
    assert [r.origin for r in rows] == [
        "masked_addresses.csv:suite", "masked_addresses.csv:building", "masked_addresses.csv:building"]
    assert rows[2].note == "spelling" and all(r.status == "existing" for r in rows)


def test_read_lists_records_match_kind_and_the_evidence_columns(tmp_path):
    (tmp_path / "masked_addresses.csv").write_text(
        LIST_HEADER
        + '28 LIBERTY ST,10005,,building,registered_agent,,"top names",56599,,dos_process,justfixwow-2026-05-29,unreviewed\n'
        + "805 THIRD AVENUE 1100,,,suite,,Delta Management suite only,,,,,,\n"
        + "20 TUCKAHOE RD,,YONKERS NY,building,,blank ZIP,,,,,,\n")
    rows = mt.read_lists(tmp_path)
    assert [r.match for r in rows] == ["building", "suite", "building"]
    assert (rows[0].list_kind, rows[0].dos_process_entities, rows[0].basis, rows[0].review_status) == (
        "registered_agent", "56599", "top names", "unreviewed")
    assert rows[2].city_state == "YONKERS NY" and rows[1].note == "Delta Management suite only"


def test_a_blank_match_means_building_and_any_other_value_stops_the_read(tmp_path):
    import pytest
    (tmp_path / "masked_addresses.csv").write_text(LIST_HEADER + "1 A ST,10001,,,,,,,,,,\n")
    assert mt.read_lists(tmp_path)[0].origin == "masked_addresses.csv:building"
    (tmp_path / "masked_addresses.csv").write_text(LIST_HEADER + "1 A ST,10001,,network,,,,,,,,\n")
    with pytest.raises(ValueError, match="line 2"):
        mt.read_lists(tmp_path)


def test_a_suite_row_is_counted_by_its_exact_address_not_the_building(tmp_path):
    (tmp_path / "masked_addresses.csv").write_text(
        LIST_HEADER + "805 THIRD AVENUE 1100,,,suite,,suite,,,,,,\n805 THIRD AVENUE,10022,,building,,building,,,,,,\n")
    counts = [
        {"p": "805 THIRD AVENUE 1100", "nodes": 1, "names": 1, "portfolios": 1, "masked_nodes": 1},
        {"p": "805 THIRD", "nodes": 15, "names": 12, "portfolios": 1, "masked_nodes": 0},
    ]
    cypher = _fake_cypher(counts, [{"p": "805 THIRD", "nodes": 15, "groups": 6}])
    rows = mt.run_triage(mt.read_lists(tmp_path), _fake_sql([], []), cypher)
    by = {(r["address"]): r for r in rows}
    assert by["805 THIRD AVENUE 1100"]["graph_nodes"] == 1 and by["805 THIRD AVENUE 1100"]["masked_nodes"] == 1
    assert by["805 THIRD AVENUE"]["graph_nodes"] == 15 and by["805 THIRD AVENUE"]["masked_nodes"] == 0
    assert by["805 THIRD AVENUE 1100"]["match"] == "suite" and by["805 THIRD AVENUE"]["match"] == "building"
    calls = {q: p for q, p in cypher.calls}
    assert calls[mt.GRAPH_COUNTS_EXACT.id] == {"ps": ["805 THIRD AVENUE 1100"]}
    assert calls[mt.GRAPH_COUNTS.id] == {"ps": ["805 THIRD"]}


def test_the_list_evidence_columns_reach_the_review_file(tmp_path):
    (tmp_path / "masked_addresses.csv").write_text(
        LIST_HEADER + '28 LIBERTY ST,10005,,building,registered_agent,,"top names",56599,,dos_process,s,unreviewed\n')
    row = mt.run_triage(mt.read_lists(tmp_path), _fake_sql([], []), _fake_cypher([], []))[0]
    assert (row["match"], row["list_kind"], row["dos_process_entities"], row["basis"], row["review_status"]) == (
        "building", "registered_agent", "56599", "top names", "unreviewed")


def test_exact_queries_match_the_address_string_and_comma_only():
    assert "STARTS WITH p + ','" in mt.GRAPH_COUNTS_EXACT.text and "p + ' '" not in mt.GRAPH_COUNTS_EXACT.text
    assert "p + ' '" not in mt.GRAPH_GROUPS_EXACT.text and "p + ' '" in mt.GRAPH_COUNTS.text


def _fake_sql(candidates, stats):
    calls = []

    def run(query, params):
        calls.append((query.id, params))
        if query.id == mt.HPD_CANDIDATES.id:
            return candidates
        if query.id == mt.HPD_STATS.id:
            return [s for s in stats if s["key"] in params["keys"]]
        raise AssertionError(query.id)

    run.calls = calls
    return run


def _fake_cypher(counts, groups):
    calls = []

    def run(query, params):
        calls.append((query.id, params))
        if query.id in (mt.GRAPH_COUNTS.id, mt.GRAPH_COUNTS_EXACT.id):
            return [c for c in counts if c["p"] in params["ps"]]
        if query.id in (mt.GRAPH_GROUPS.id, mt.GRAPH_GROUPS_EXACT.id):
            return [g for g in groups if g["p"] in params["ps"]]
        raise AssertionError(query.id)

    run.calls = calls
    return run


def test_run_triage_end_to_end_with_canned_results(tmp_path):
    existing = mt.read_lists(_lists(tmp_path))
    candidates = [
        # already covered by '50 WEST 17TH ST' on the list: left out
        {"key": "50|WEST|17", "house": "50", "street": "WEST 17TH STREET", "zip": "10011", "buildings": 181, "officer_surnames": 148},
        # two spellings of one new address: the bigger row wins
        {"key": "450|SEVENTH|", "house": "450", "street": "SEVENTH AVENUE", "zip": "10123", "buildings": 89, "officer_surnames": 37},
        {"key": "450|SEVENTH|", "house": "450", "street": "7TH AVENUE", "zip": "10123", "buildings": 3, "officer_surnames": 20},
    ]
    stats = [
        {"key": "244|WEST|54", "buildings": 139, "officer_surnames": 44, "agent_surnames": 1},
        {"key": "50|WEST|17", "buildings": 181, "officer_surnames": 148, "agent_surnames": 11},
        {"key": "450|SEVENTH|", "buildings": 89, "officer_surnames": 37, "agent_surnames": 10},
    ]
    counts = [
        {"p": "244 WEST 54 STREET 702", "nodes": 12, "names": 12, "portfolios": 12, "masked_nodes": 12},
        {"p": "50 WEST 17", "nodes": 115, "names": 113, "portfolios": 113, "masked_nodes": 115},
        {"p": "450 SEVENTH", "nodes": 35, "names": 35, "portfolios": 1, "masked_nodes": 0},
    ]
    groups = [{"p": "450 SEVENTH", "nodes": 35, "groups": 35}]
    sql, cypher = _fake_sql(candidates, stats), _fake_cypher(counts, groups)

    rows = mt.run_triage(existing, sql, cypher)

    by_address = {r["address"]: r for r in rows}
    assert by_address["450 SEVENTH AVENUE"]["bucket"] == "AUTO MASK (strict)"
    assert by_address["450 SEVENTH AVENUE"]["status"] == "candidate"
    assert by_address["244 WEST 54 STREET 702"]["bucket"] == "KEEP MASKED"
    assert by_address["178 WALWORTH STREET"]["bucket"] == "NO EFFECT"          # no graph nodes, no HPD match
    assert not any(r["address"].startswith("50 WEST 17 ") and r["status"] == "candidate" for r in rows)
    assert len([r for r in rows if r["status"] == "candidate"]) == 1
    # only addresses that are not masked in the graph are sent to the independence query
    groups_call = [p for q, p in cypher.calls if q == mt.GRAPH_GROUPS.id]
    assert groups_call == [{"ps": ["450 SEVENTH"]}]
    assert [r["bucket"] for r in rows][0] == "AUTO MASK (strict)"             # buckets come out in review order


def test_extras_are_added_unless_the_list_already_covers_them(tmp_path):
    existing = mt.read_lists(_lists(tmp_path))
    extras = [Row("candidate", "added by hand", "5676 RIVERDALE AVE", "10471"),
              Row("candidate", "added by hand", "244 WEST 54TH ST", "10019")]
    rows = mt.run_triage(existing, _fake_sql([], []), _fake_cypher([], []), extras=extras)
    assert [r["address"] for r in rows if r["status"] == "candidate"] == ["5676 RIVERDALE AVE"]


def test_carry_decisions_copies_by_address_and_zip(tmp_path):
    rows = [{"address": "450 SEVENTH AVENUE", "zip": "10123", "decision": "", "reason": ""},
            {"address": "1 DOCK 72ND WAY", "zip": "11205", "decision": "", "reason": ""}]
    old = tmp_path / "old.csv"
    with old.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["address", "zip", "decision", "reason"])
        w.writeheader()
        w.writerow({"address": "450 SEVENTH AVENUE", "zip": "10123", "decision": "MASK", "reason": "office tower"})
    assert mt.carry_decisions(rows, old) == 1
    assert rows[0]["decision"] == "MASK" and rows[1]["decision"] == ""


def test_skip_decided_drops_settled_rows_but_keeps_unsure_and_blank(tmp_path):
    rows = [{"address": "A", "zip": "1"}, {"address": "B", "zip": "2"}, {"address": "C", "zip": "3"},
            {"address": "D", "zip": "4"}, {"address": "A", "zip": ""}]
    old = tmp_path / "old.csv"
    with old.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["address", "zip", "decision", "reason"])
        w.writeheader()
        w.writerow({"address": "A", "zip": "1", "decision": "DO NOT MASK", "reason": "x"})
        w.writerow({"address": "B", "zip": "2", "decision": "UNSURE", "reason": "x"})
        w.writerow({"address": "C", "zip": "3", "decision": "", "reason": ""})
        w.writerow({"address": "D", "zip": "4", "decision": "keep masked", "reason": "x"})
    kept, dropped = mt.skip_decided(rows, old)
    assert dropped == 2
    assert [(r["address"], r["zip"]) for r in kept] == [("B", "2"), ("C", "3"), ("A", "")]


def test_write_csv_uses_the_fixed_column_order(tmp_path):
    row = {c: "" for c in mt.COLUMNS}
    row["bucket"] = "REVIEW"
    out = tmp_path / "out.csv"
    mt.write_csv([row], out)
    assert out.read_text().splitlines()[0].split(",")[:3] == ["bucket", "why", "status"]


def test_proposed_rows_get_candidate_status_and_the_strict_rules(tmp_path):
    rows = mt.read_lists(_lists(tmp_path), as_candidates=True)
    assert all(r.status == "candidate" for r in rows) and rows[1].origin == "masked_addresses.csv:building"
    counts = [{"p": "50 WEST 17", "nodes": 35, "names": 35, "portfolios": 1, "masked_nodes": 0}]
    out = mt.run_triage(rows, _fake_sql([], []), _fake_cypher(counts, [{"p": "50 WEST 17", "nodes": 35, "groups": 35}]))
    by = {r["address"]: r for r in out}
    assert by["50 WEST 17TH ST"]["status"] == "candidate"
    assert by["50 WEST 17TH ST"]["bucket"] in ("REVIEW", "HOLD (one operator?)")    # no HPD surnames: never AUTO MASK


def test_skip_decided_matches_spelling_variants_of_the_same_building(tmp_path):
    prev = tmp_path / "prev.csv"
    prev.write_text("address,zip,decision\n1360 EAST 14TH STREET,11230,DO NOT MASK\n10 BANK ST,,UNMASK\n5 A ST,10001,UNSURE\n")
    rows = [{"address": "1360 EAST 14TH", "zip": "11230"}, {"address": "1360 EAST 14TH", "zip": "11229"},
            {"address": "10 BANK ST", "zip": "10606"}, {"address": "10 BANK STREET", "zip": ""}, {"address": "5 A ST", "zip": "10001"}]
    kept, dropped = mt.skip_decided(rows, prev)
    assert dropped == 2 and [(r["address"], r["zip"]) for r in kept] == [("1360 EAST 14TH", "11229"), ("10 BANK ST", "10606"), ("5 A ST", "10001")]


def test_a_listed_row_that_masks_none_of_its_nodes_is_flagged_not_kept():
    bucket, why, _ = classify("existing", nodes=242, portfolios=240, masked=0, groups=None, officers=251)
    assert bucket == "REVIEW: partly masked" and "242 of 242 nodes" in why
    assert classify("existing", nodes=2, portfolios=2, masked=0, groups=None, officers=5)[0] in ("REVIEW: possibly over-masked", "KEEP MASKED")
    assert classify("candidate", nodes=40, portfolios=1, masked=0, groups=40, officers=50)[0] == "AUTO MASK (strict)"
