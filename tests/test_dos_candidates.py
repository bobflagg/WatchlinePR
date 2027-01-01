from watchline.pr import dos_candidates as dc


def fake(hubs, hpd):
    def run(query, params):
        if query.id == dc.DOS_HUBS.id:
            assert params == {"min_entities": 20}
            return hubs
        assert query.id == dc.HPD_HOUSES.id and set(params["houses"]) == {h["house"] for h in hubs}
        return hpd
    return run


HUBS = [
    {"house": "28", "street": "LIBERTY ST", "zip": "10005", "entities": 56599, "top_name": "C T CORPORATION  SYSTEM"},
    {"house": "418", "street": "BROADWAY", "zip": "12207", "entities": 93464, "top_name": "REGISTERED AGENTS INC."},
    {"house": "122", "street": "W 42ND", "zip": "10168", "entities": 25, "top_name": None},
]
HPD = [{"house": "28", "zip": "10005", "first_word": "LIBERTY"}, {"house": "122", "zip": "10168", "first_word": "WEST"}]


def test_only_hubs_that_hpd_lists_as_a_business_address_become_rows():
    rows, counts = dc.candidates(fake(HUBS, HPD), snapshot="s")
    assert counts == {"dos_hubs": 3, "in_hpd": 2}
    assert [r["address"] for r in rows] == ["28 LIBERTY ST", "122 W 42ND"]      # 418 Broadway is not an HPD address


def test_rows_use_the_list_layout_and_start_unreviewed():
    row = dc.candidates(fake(HUBS, HPD), snapshot="dos_active_corporations-2027-01-01")[0][0]
    assert list(row) == list(dc.LIST_COLUMNS)
    assert (row["match"], row["kind"], row["sources"], row["review_status"]) == ("building", "unknown", "dos_process", "unreviewed")
    assert row["dos_process_entities"] == "56599" and row["snapshot_id"] == "dos_active_corporations-2027-01-01"
    assert row["basis"] == "most common process name: C T CORPORATION SYSTEM; 56,599 entities"


def test_a_compass_letter_matches_the_spelled_out_word_and_a_missing_name_is_left_out():
    rows = dc.candidates(fake(HUBS, HPD), snapshot="s")[0]
    assert rows[1]["basis"] == "25 entities"


def test_no_hubs_means_no_second_query():
    def run(query, params):
        assert query.id == dc.DOS_HUBS.id
        return []
    assert dc.candidates(run, snapshot="s") == ([], {"dos_hubs": 0, "in_hpd": 0})
