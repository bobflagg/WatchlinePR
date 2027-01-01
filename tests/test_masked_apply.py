import csv

from watchline.pr import masked_apply as ma

COLUMNS = ["address", "zip", "city_state", "match", "kind", "note", "basis", "dos_process_entities",
           "hpd_agent_registrations", "sources", "snapshot_id", "review_status"]


def lrow(address, zip_code="", match="building", **kw):
    r = {c: "" for c in COLUMNS}
    r.update(address=address, zip=zip_code, match=match, **kw)
    return r


def rev(address, decision, zip_code="", approved="", **kw):
    return {"address": address, "zip": zip_code, "decision": decision, "approved": approved, "reason": "Appears to be a shared office.",
            "evidence": "", "list_kind": "", "match": "", "city_state": "", **kw}


LIST = [
    lrow("28 LIBERTY ST", "10005", kind="registered_agent", sources="dos_process", snapshot_id="justfixwow-2026-05-29",
         review_status="unreviewed"),
    lrow("10 BANK ST", "10606", note="agent"),
    lrow("805 THIRD AVENUE 1100", match="suite", note="Delta Management suite only"),
]


def test_a_mask_needs_approval_and_adds_a_row_with_provenance():
    r = rev("450 SEVENTH AVENUE", "MASK", "10123", list_kind="management_office", evidence="https://firm.example/about")
    assert ma.plan(LIST, [r], date="2027-01-01").of("skip")[0].why == "a MASK needs approved=yes"
    p = ma.plan(LIST, [{**r, "approved": "yes"}], date="2027-01-01")
    new = ma.apply_plan(LIST, p, date="2027-01-01")
    assert len(new) == 4 and new[-1]["address"] == "450 SEVENTH AVENUE" and new[-1]["match"] == "building"
    assert (new[-1]["kind"], new[-1]["sources"], new[-1]["snapshot_id"], new[-1]["review_status"]) == (
        "management_office", "masked_review", "masked_review-2027-01-01", "reviewed")
    assert new[-1]["basis"] == "https://firm.example/about" and new[-1]["note"].startswith("Appears")


def test_a_new_row_without_a_kind_is_unknown():
    p = ma.plan(LIST, [rev("5 A ST", "MASK", "10001", approved="yes")], date="2027-01-01")
    assert ma.apply_plan(LIST, p, date="2027-01-01")[-1]["kind"] == "unknown"


def test_an_unmask_removes_the_row_only_when_approved():
    r = rev("10 BANK ST", "UNMASK", "10606")
    assert [a.kind for a in ma.plan(LIST, [r], date="d").actions] == ["skip"]
    p = ma.plan(LIST, [{**r, "approved": "Yes"}], date="d")
    assert [x["address"] for x in ma.apply_plan(LIST, p, date="d")] == ["28 LIBERTY ST", "805 THIRD AVENUE 1100"]


def test_keep_masked_records_checked_or_reviewed_and_extends_the_old_values():
    r = rev("28 LIBERTY ST", "KEEP MASKED", "10005")
    new = ma.apply_plan(LIST, ma.plan(LIST, [r], date="2027-01-01"), date="2027-01-01")[0]
    assert new["review_status"] == "checked" and new["sources"] == "dos_process; masked_review"
    assert new["snapshot_id"] == "justfixwow-2026-05-29; masked_review-2027-01-01" and new["kind"] == "registered_agent"
    new2 = ma.apply_plan(LIST, ma.plan(LIST, [{**r, "approved": "yes"}], date="d"), date="d")[0]
    assert new2["review_status"] == "reviewed"


def test_a_second_run_changes_nothing():
    reviewed = [rev("28 LIBERTY ST", "KEEP MASKED", "10005"), rev("450 SEVENTH AVENUE", "MASK", "10123", approved="yes"),
                rev("10 BANK ST", "UNMASK", "10606", approved="yes")]
    once = ma.apply_plan(LIST, ma.plan(LIST, reviewed, date="2027-01-01"), date="2027-01-01")
    again = ma.plan(once, reviewed, date="2027-01-01")
    assert [a.kind for a in again.actions] == ["skip", "skip", "skip"]
    assert ma.apply_plan(once, again, date="2027-01-01") == once


def test_a_pipeline_check_never_downgrades_a_person_review():
    done = [lrow("28 LIBERTY ST", "10005", sources="masked_review", snapshot_id="masked_review-2026-12-31", review_status="reviewed")]
    assert ma.plan(done, [rev("28 LIBERTY ST", "KEEP MASKED", "10005")], date="d").of("skip")


def test_mask_on_a_listed_row_fills_provenance_and_keeps_its_kind():
    listed = [lrow("1610 RICHMOND RD", "10304", note="Island Condo LLC: management office")]
    p = ma.plan(listed, [rev("1610 RICHMOND RD", "MASK", "10304", approved="yes", list_kind="management_office")], date="2026-12-31")
    row = ma.apply_plan(listed, p, date="2026-12-31")[0]
    assert (row["kind"], row["sources"], row["review_status"], row["note"]) == (
        "management_office", "masked_review", "reviewed", "Island Condo LLC: management office")


def test_other_decisions_and_unlisted_keep_rows_change_nothing():
    reviewed = [rev("1 A ST", "UNSURE"), rev("2 B ST", "DO NOT MASK"), rev("", ""), rev("9 Z ST", "KEEP MASKED")]
    p = ma.plan(LIST, reviewed, date="d")
    assert [a.kind for a in p.actions] == ["skip"] and "not on the list" in p.actions[0].why


def test_a_suite_and_a_building_with_one_address_are_told_apart_by_match():
    both = [lrow("909 THIRD AVENUE", "10022"), lrow("909 THIRD AVENUE", match="suite", note="shared suite")]
    r = rev("909 THIRD AVENUE", "UNMASK", approved="yes", match="suite")
    left = ma.apply_plan(both, ma.plan(both, [r], date="d"), date="d")
    assert [(x["zip"], x["match"]) for x in left] == [("10022", "building")]
    blank = ma.plan(both, [rev("909 THIRD AVENUE", "UNMASK", approved="yes")], date="d")   # an old review file, no match column
    assert blank.of("remove")[0].row["match"] == "suite"
    twin = [lrow("5 A ST", "10001"), lrow("5 A ST", "10001", match="suite")]
    amb = ma.plan(twin, [rev("5 A ST", "UNMASK", "10001", approved="yes")], date="d")
    assert not amb.of("remove") and "more than one list row" in amb.of("skip")[0].why


def test_a_mask_for_a_building_the_list_already_covers_adds_nothing():
    listed = [lrow("231 WEST 29TH ST", "10001"), lrow("20 TUCKAHOE RD", city_state="YONKERS NY")]
    p = ma.plan(listed, [rev("231 WEST 29TH STREET", "MASK", "10001", approved="yes")], date="d")
    assert not p.of("add") and "already covered by list row 231 WEST 29TH ST" in p.of("skip")[0].why
    assert ma.plan(listed, [rev("231 WEST 29TH STREET", "MASK", "10002", approved="yes")], date="d").of("add")
    suite = ma.plan(listed, [rev("231 WEST 29TH STREET 901", "MASK", approved="yes", match="suite")], date="d")
    assert suite.of("add")[0].row["match"] == "suite"


def test_the_list_round_trips_byte_for_byte_and_keeps_its_line_endings(tmp_path):
    for nl in ("\n", "\r\n"):
        path = tmp_path / "masked_addresses.csv"
        body = nl.join([",".join(COLUMNS), '28 LIBERTY ST,10005,,building,registered_agent,,"top, names",56599,,dos_process,s,unreviewed', ""])
        path.write_bytes(body.encode())
        cols, rows, ending = ma.read_list(path)
        ma.write_list(path, cols, rows, ending)
        assert path.read_bytes() == body.encode() and cols == COLUMNS


def test_describe_lists_every_action():
    p = ma.plan(LIST, [rev("10 BANK ST", "UNMASK", "10606", approved="yes"), rev("28 LIBERTY ST", "KEEP MASKED", "10005")], date="d")
    text = "\n".join(ma.describe(p))
    assert "REMOVE" in text and "RECORD" in text


def test_a_new_row_starts_as_a_copy_of_its_seed_row_and_keeps_its_dos_provenance():
    seed = [lrow("543 BEDFORD AVE", "11211", kind="unknown", basis="most common process name: X; 1,147 entities",
                 dos_process_entities="1147", sources="dos_process", snapshot_id="dos_active_corporations-2027-01-01",
                 review_status="unreviewed")]
    r = rev("543 BEDFORD AVE", "MASK", "11211", approved="yes", evidence="https://firm.example/about")
    row = ma.apply_plan([], ma.plan([], [r], date="2027-01-01", seed=seed), date="2027-01-01")[0]
    assert row["dos_process_entities"] == "1147" and row["kind"] == "unknown"
    assert row["sources"] == "dos_process; masked_review"
    assert row["snapshot_id"] == "dos_active_corporations-2027-01-01; masked_review-2027-01-01"
    assert row["basis"].startswith("most common process name: X; 1,147 entities; evidence: https://firm")
    assert row["review_status"] == "reviewed"
    given = ma.apply_plan([], ma.plan([], [{**r, "list_kind": "registered_agent"}], date="d", seed=seed), date="d")[0]
    assert given["kind"] == "registered_agent"
