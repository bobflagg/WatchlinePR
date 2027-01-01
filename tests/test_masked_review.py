import csv
import json
import re

import pytest

from watchline.pr import masked_review as mr
from watchline.pr.research_agent import Hit


def names_rows(officers, agents=(), owners=()):
    rows = [{"type": "HeadOfficer", "who": n, "registrations": c} for n, c in officers]
    rows += [{"type": "Agent", "who": n, "registrations": c} for n, c in agents]
    rows += [{"type": "CorporateOwner", "who": n, "registrations": c} for n, c in owners]
    return rows


def fake_sql(total, rows):
    def run(query, params):
        return [{"registrations": total}] if query.id == mr.ROLE_TOTAL.id else rows
    return run


HUB = fake_sql(145, names_rows([(f"PERSON {i}", 3) for i in range(30)] + [("TOM ROSENBERG", 41), ("ARI KOTH", 23)],
                               agents=[("AGENT A", 8)]))
OPERATOR = fake_sql(84, names_rows([("SEFIK GUNES", 58), ("ANGIE RODRIGUEZ", 22), ("OTHER ONE", 2)],
                                   agents=[("SEFIK GUNES", 39), ("DAVID RADONCIC", 10)]))


class FakeTools:
    def __init__(self, hits=None, fail=False):
        self.hits, self.fail, self.queries = hits if hits is not None else [Hit("Firm", "https://firm.example/about", "A property management firm")], fail, []

    def search(self, query, domains=()):
        self.queries.append(query)
        if self.fail:
            raise RuntimeError("boom")
        return self.hits


def answer(decision, reason="Appears to be so.", evidence=("https://firm.example/about",)):
    return lambda system, user: json.dumps({"decision": decision, "reason": reason, "evidence": list(evidence)})


def row(bucket=mr.CANDIDATE_BUCKET, address="543 BEDFORD AVE", zip_code="11211", **extra):
    return {"bucket": bucket, "why": "mixed", "address": address, "zip": zip_code, "decision": "", "reason": "", **extra}


# ---------- keys and patterns ----------

def py(pattern):
    return re.compile(pattern.replace(r"\M", r"\b"), re.I)


def test_street_pattern_matches_the_spellings_people_type():
    east = py(mr.street_pattern("452 EAST 149TH STREET"))
    assert all(east.search(s) for s in ("EAST 149TH STREET", "E 149 ST", "E. 149TH STREET", "EAST 149"))
    assert not east.search("EAST 14TH STREET") and not east.search("WEST 149TH STREET")
    ave = py(mr.street_pattern("5014 16TH AVE"))
    assert ave.search("16TH AVENUE") and ave.search("16 AVENUE") and not ave.search("167 STREET")
    word = py(mr.street_pattern("543 BEDFORD AVE"))
    assert word.search("BEDFORD AVENUE") and word.search("BEDFORD") and not word.search("BEDFORDS")


def test_house_numbers_try_the_hyphen_and_the_plain_form():
    assert mr.house_numbers("38 15 149TH ST") == ["38-15", "3815"]
    assert mr.house_numbers("543 BEDFORD AVE") == ["543"]


def test_name_key_merges_spelling_variants():
    variants = ["LANGSAM PROPERTY SERVICES CORP", "LANGSAM PROP. SER. CORP.", "LANGSAM PROPERTY SERV. CORP."]
    assert len({mr.name_key(v) for v in variants}) == 1
    assert mr.name_key("MARK ENGEL") != mr.name_key("MARK ENGLE")


# ---------- signals ----------

def test_a_hub_and_an_operator_read_differently():
    hub = mr.collect_signals("543 BEDFORD AVE", "11211", HUB)
    op = mr.collect_signals("452 EAST 149TH STREET", "10455", OPERATOR)
    assert mr.hub_pattern(hub) and not mr.operator_pattern(hub)
    assert mr.operator_pattern(op) and not mr.hub_pattern(op)
    assert op.top_officers[0] == ("SEFIK GUNES", 58)
    assert "84 registrations" in op.summary()


def test_spelling_variants_do_not_inflate_the_officer_count():
    rows = names_rows([("LANGSAM PROPERTY SERVICES CORP", 77), ("LANGSAM PROP. SER. CORP.", 43)])
    sig = mr.collect_signals("1601 BRONXDALE AVE", "10462", fake_sql(120, rows))
    assert sig.officers == 1 and sig.top_officers == [("LANGSAM", 77)]


def test_few_registrations_support_no_pattern():
    sig = mr.collect_signals("1 MAIN ST", "", fake_sql(4, names_rows([("A B", 4)])))
    assert not mr.hub_pattern(sig) and not mr.operator_pattern(sig)


# ---------- guard ----------

HITS = [{"query": "q", "title": "Firm", "url": "https://firm.example/about", "snippet": "x"}]


def sig_of(runner, address="543 BEDFORD AVE"):
    return mr.collect_signals(address, "", runner)


def test_mask_needs_a_hub_pattern_and_a_cited_source():
    hub = sig_of(HUB)
    ok = mr.guard(mr.CANDIDATE_BUCKET, {"decision": "MASK", "reason": "r", "evidence": ["https://firm.example/about"]}, hub, HITS)
    assert ok[0] == "MASK" and ok[2] == ["https://firm.example/about"]
    no_source = mr.guard(mr.CANDIDATE_BUCKET, {"decision": "MASK", "reason": "r", "evidence": []}, hub, HITS)
    assert no_source[0] == "UNSURE" and "no web source" in no_source[1]
    invented = mr.guard(mr.CANDIDATE_BUCKET, {"decision": "MASK", "reason": "r", "evidence": ["https://made.up"]}, hub, HITS)
    assert invented[0] == "UNSURE"
    not_hub = mr.guard(mr.CANDIDATE_BUCKET, {"decision": "MASK", "reason": "r", "evidence": ["https://firm.example/about"]}, sig_of(OPERATOR), HITS)
    assert not_hub[0] == "UNSURE" and "does not clearly support" in not_hub[1]


def test_unmask_needs_an_operator_pattern():
    a = {"decision": "UNMASK", "reason": "r", "evidence": ["https://firm.example/about"]}
    assert mr.guard(mr.MASKED_BUCKET, a, sig_of(OPERATOR), HITS)[0] == "UNMASK"
    assert mr.guard(mr.MASKED_BUCKET, a, sig_of(HUB), HITS)[0] == "UNSURE"


def test_status_quo_decisions_pass_without_evidence():
    assert mr.guard(mr.CANDIDATE_BUCKET, {"decision": "DO NOT MASK", "reason": "r"}, sig_of(HUB), [])[0] == "DO NOT MASK"
    assert mr.guard(mr.MASKED_BUCKET, {"decision": "KEEP MASKED", "reason": "r"}, sig_of(OPERATOR), [])[0] == "KEEP MASKED"


def test_a_value_from_the_other_bucket_or_junk_is_unsure():
    assert mr.guard(mr.CANDIDATE_BUCKET, {"decision": "UNMASK"}, sig_of(OPERATOR), HITS)[0] == "UNSURE"
    assert mr.guard(mr.MASKED_BUCKET, {}, sig_of(OPERATOR), HITS)[0] == "UNSURE"


def test_parse_answer_finds_json_in_chatty_output():
    assert mr.parse_answer('Sure! {"decision": "MASK"} done')["decision"] == "MASK"
    assert mr.parse_answer("no json") == {} and mr.parse_answer(None) == {}


# ---------- the run ----------

def test_review_row_end_to_end_for_a_hub():
    tools = FakeTools()
    state = mr.review_row(row(), mr.Deps(HUB, tools, answer("MASK")))
    assert state["decision"] == "MASK" and state["evidence"] == ["https://firm.example/about"]
    assert tools.queries[0].startswith('"543 Bedford Ave"') and len(tools.queries) == 1 + 3


def test_review_row_without_a_model_fills_signals_and_says_unsure():
    state = mr.review_row(row(), mr.Deps(HUB))
    assert state["decision"] == "UNSURE" and "No model" in state["reason"] and "145 registrations" in state["reason"]


def test_a_failed_search_or_model_call_leaves_the_row_unsure_not_broken():
    state = mr.review_row(row(), mr.Deps(HUB, FakeTools(fail=True), answer("MASK")))
    assert state["decision"] == "UNSURE"     # no usable web source
    def broken(system, user):
        raise RuntimeError("down")
    assert mr.review_row(row(), mr.Deps(HUB, FakeTools(), broken))["decision"] == "UNSURE"


def test_prompt_lists_only_the_allowed_decisions_for_the_bucket():
    sig = sig_of(HUB)
    assert "MASK, DO NOT MASK, UNSURE" in mr.prompt(row(), sig, HITS)
    assert "KEEP MASKED, UNMASK, UNSURE" in mr.prompt(row(mr.MASKED_BUCKET), sig, HITS)


def test_build_graph_runs_the_same_nodes():
    pytest.importorskip("langgraph")
    graph = mr.build_graph(mr.Deps(HUB, FakeTools(), answer("MASK")))
    assert graph.invoke({"row": row()})["decision"] == "MASK"


# ---------- the file ----------

def write_review(path, rows):
    cols = ["bucket", "why", "status", "address", "zip", "decision", "reason"]
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows([{c: r.get(c, "") for c in cols} for r in rows])


def test_review_file_fills_only_the_review_buckets_and_adds_columns(tmp_path):
    src, out = tmp_path / "in.csv", tmp_path / "out.csv"
    write_review(src, [row(), row(mr.MASKED_BUCKET, "452 EAST 149TH STREET", "10455"),
                       {"bucket": "KEEP MASKED", "address": "1 UNION SQUARE WEST"},
                       {**row(address="9 DONE ST"), "decision": "MASK", "reason": "earlier"}])
    counts = mr.review_file(src, out, mr.Deps(HUB, FakeTools(), answer("DO NOT MASK")))
    rows = list(csv.DictReader(out.open()))
    assert counts == {"DO NOT MASK": 1, "UNSURE": 1} or sum(counts.values()) == 2
    assert rows[0]["decision"] == "DO NOT MASK" and rows[0]["sql_signals"].startswith("145 registrations")
    assert rows[2]["decision"] == "" and rows[3]["reason"] == "earlier"      # untouched rows
    assert "evidence" in rows[0]


def test_review_file_limit_address_filter_and_redo(tmp_path):
    src, out = tmp_path / "in.csv", tmp_path / "out.csv"
    write_review(src, [row(address="1 A ST"), row(address="2 B ST"), row(address="3 C ST")])
    assert sum(mr.review_file(src, out, mr.Deps(HUB), limit=2).values()) == 2
    assert sum(mr.review_file(src, out, mr.Deps(HUB), only="B ST").values()) == 1
    write_review(src, [{**row(address="1 A ST"), "decision": "MASK"}])
    assert mr.review_file(src, out, mr.Deps(HUB)) == {}
    assert mr.review_file(src, out, mr.Deps(HUB), skip_done=False) == {"UNSURE": 1}


def test_kind_follows_the_bucket_or_the_status():
    assert mr.kind({"bucket": mr.MASKED_BUCKET}) == mr.MASKED_BUCKET
    assert mr.kind({"bucket": "REVIEW: partly masked", "status": "existing"}) == mr.MASKED_BUCKET
    assert mr.kind({"bucket": "HOLD (one operator?)", "status": "candidate"}) == mr.CANDIDATE_BUCKET


def test_review_file_buckets_option_reviews_calibration_rows(tmp_path):
    src, out = tmp_path / "in.csv", tmp_path / "out.csv"
    write_review(src, [{**row(address="452 EAST 149TH STREET", zip_code="10455"), "bucket": "HOLD (one operator?)", "status": "candidate"},
                       {**row(), "bucket": "REVIEW: partly masked", "status": "existing"}, row(address="9 NEW ST")])
    assert sum(mr.review_file(src, out, mr.Deps(OPERATOR, FakeTools(), answer("DO NOT MASK"))).values()) == 1   # default buckets
    both = ("HOLD (one operator?)", "REVIEW: partly masked")
    counts = mr.review_file(src, out, mr.Deps(OPERATOR, FakeTools(), answer("DO NOT MASK")), buckets=both)
    rows = list(csv.DictReader(out.open()))
    assert counts == {"DO NOT MASK": 1, "UNSURE": 1}            # the masked row may not answer DO NOT MASK
    assert rows[0]["decision"] == "DO NOT MASK" and rows[1]["decision"] == "UNSURE"
    assert mr.bucket_tally(src)["HOLD (one operator?)"] == 1


def test_an_unusable_answer_is_quoted_in_the_reason():
    state = mr.review_row(row(), mr.Deps(HUB, FakeTools(), lambda s, u: "I think this is a hub, so mask it."))
    assert state["decision"] == "UNSURE" and "It answered: I think this is a hub" in state["reason"]
    empty = mr.review_row(row(), mr.Deps(HUB, FakeTools(), lambda s, u: ""))
    assert "It returned no text" in empty["reason"]


def test_who_owns_what_pages_are_never_kept_as_leads_or_evidence():
    wow = Hit("WOW", "https://whoownswhat.justfix.org/en/legacy/address/BRONX/2376/RYER%20AVENUE/summary", "portfolio")
    good = Hit("Firm", "https://firm.example/about", "a firm")
    tools = FakeTools(hits=[wow, good])
    hits = mr.gather_hits(tools, ["q"])
    assert [h["url"] for h in hits] == ["https://firm.example/about"]
    state = mr.review_row(row(), mr.Deps(HUB, tools, answer("MASK", evidence=[wow.url, good.url])))
    assert state["evidence"] == [good.url]


def test_banned_words_are_found_and_the_model_gets_one_retry():
    assert set(mr.banned_words("owner of buildings; no connection; they own it")) == {"owner of", "no connection", "they own"}
    assert mr.banned_words("Stellar's own contact page lists its own office; owner on record; registered as owner") == []
    assert mr.banned_words("The firm appears to be the owner on record.") == []
    assert set(mr.banned_words("It owns the lot, an unrelated firm, not connected")) == {"owns", "unrelated", "not connected"}
    replies = iter([json.dumps({"decision": "DO NOT MASK", "reason": "An owner of many buildings.", "evidence": []}),
                    json.dumps({"decision": "DO NOT MASK", "reason": "Appears to be the owner on record of many buildings.", "evidence": []})])
    state = mr.review_row(row(), mr.Deps(OPERATOR, FakeTools(), lambda s, u: next(replies)))
    assert state["reason"] == "Appears to be the owner on record of many buildings."


def test_wording_that_stays_banned_after_the_retry_is_flagged():
    state = mr.review_row(row(), mr.Deps(OPERATOR, FakeTools(), answer("DO NOT MASK", "They own the lot.", [])))
    assert state["decision"] == "DO NOT MASK" and state["reason"].startswith("[check wording: they own")


def test_the_prompt_asks_for_hedged_wording_and_avoids_the_banned_words_itself():
    assert not mr.banned_words(mr.SYSTEM.split("Wording:")[0])
    assert "owner on record" in mr.SYSTEM and "directory, aggregator" in mr.SYSTEM


def test_a_change_needs_a_source_that_is_not_a_directory():
    hub = sig_of(HUB)
    hits = HITS + [{"query": "q", "title": "Dir", "url": "https://www.bizprofile.net/x", "snippet": "x"},
                   {"query": "q", "title": "Dir", "url": "https://opengovny.com/corporation/1", "snippet": "x"}]
    only_leads = {"decision": "MASK", "reason": "r", "evidence": ["https://www.bizprofile.net/x", "https://opengovny.com/corporation/1"]}
    out = mr.guard(mr.CANDIDATE_BUCKET, only_leads, hub, hits)
    assert out[0] == "UNSURE" and "directory, aggregator" in out[1]
    mixed = {**only_leads, "evidence": only_leads["evidence"] + ["https://firm.example/about"]}
    assert mr.guard(mr.CANDIDATE_BUCKET, mixed, hub, hits)[0] == "MASK"
    assert mr.guard(mr.CANDIDATE_BUCKET, {"decision": "DO NOT MASK", "reason": "r", "evidence": only_leads["evidence"]}, hub, hits)[0] == "DO NOT MASK"
    assert not mr.first_party("https://www.pincusco.com/property/1") and mr.first_party("https://sandbergmgmt.com/about-us")


def recording_sql(base):
    seen = []
    def run(query, params):
        seen.append((query.id, params["zip"]))
        return base(query, params)
    run.seen = seen
    return run


def test_spelling_variants_of_one_address_are_reviewed_once_with_the_siblings_zip(tmp_path):
    src, out = tmp_path / "in.csv", tmp_path / "out.csv"
    write_review(src, [row(mr.MASKED_BUCKET, "10 BANK ST", "10606"), row(mr.MASKED_BUCKET, "10 BANK ST", ""),
                       row(mr.MASKED_BUCKET, "5 OTHER ST", "")])
    sql = recording_sql(HUB)
    calls = []
    def llm(system, user):
        calls.append(user)
        return answer("KEEP MASKED")(system, user)
    counts = mr.review_file(src, out, mr.Deps(sql, FakeTools(), llm))
    rows = list(csv.DictReader(out.open()))
    assert rows[0]["decision"] == rows[1]["decision"] == "KEEP MASKED" and rows[0]["reason"] == rows[1]["reason"]
    assert len(calls) == 2 and counts == {"KEEP MASKED": 3}                   # 10 Bank St once, 5 Other St once
    assert {z for _, z in sql.seen[:2]} == {"10606"}                          # the blank-ZIP row took its sibling's ZIP


def test_a_blank_zip_row_with_two_different_sibling_zips_is_not_guessed():
    rows = [row(address="418 BROADWAY", zip_code="12207"), row(address="418 BROADWAY", zip_code="10013"), row(address="418 BROADWAY", zip_code="")]
    assert mr.effective_zips(rows)[mr.address_key(rows[0])] == ""
    assert mr.effective_zips(rows[:1] + rows[2:])[mr.address_key(rows[0])] == "12207"


def test_the_prompt_asks_for_strong_sources_only_for_changes():
    assert "Only a change needs a strong source" in mr.SYSTEM and "KEEP MASKED and\nDO NOT MASK leave the list" in mr.SYSTEM
    assert not mr.first_party("https://www.youtube.com/watch?v=abc")


def test_a_change_must_be_proposed_twice_and_a_safe_answer_is_asked_once():
    calls = []
    def counting(decision):
        def llm(system, user):
            calls.append(decision)
            return answer(decision)(system, user)
        return llm
    assert mr.review_row(row(), mr.Deps(HUB, FakeTools(), counting("MASK")))["decision"] == "MASK" and len(calls) == 2
    calls.clear()
    assert mr.review_row(row(), mr.Deps(OPERATOR, FakeTools(), counting("DO NOT MASK")))["decision"] == "DO NOT MASK" and len(calls) == 1


def test_a_change_the_model_does_not_repeat_becomes_unsure():
    replies = iter([answer("MASK"), answer("DO NOT MASK")])
    state = mr.review_row(row(), mr.Deps(HUB, FakeTools(), lambda s, u: next(replies)(s, u)))
    assert state["decision"] == "UNSURE" and "second pass" in state["reason"]
    unusable = iter([answer("MASK"), lambda s, u: "not json"])
    assert mr.review_row(row(), mr.Deps(HUB, FakeTools(), lambda s, u: next(unusable)(s, u)))["decision"] == "UNSURE"


# ---------- the list's own records as evidence ----------

def test_list_counts_and_the_record_line_read_the_list_columns():
    r = {"match": "building", "list_kind": "registered_agent", "dos_process_entities": "56,599", "hpd_agent_registrations": "",
         "basis": "top process names: CT CORP (23,525)"}
    assert mr.list_count(r, "dos_process_entities") == 56599 and mr.list_count(r, "hpd_agent_registrations") == 0
    line = mr.list_record(r)
    assert "match=building" in line and "kind=registered_agent" in line and "56,599 entities use it as their DOS process address" in line
    assert mr.list_record({}) == ""


def test_a_masked_row_with_many_dos_entities_stays_masked_without_search_or_model():
    tools, calls = FakeTools(), []
    def llm(system, user):
        calls.append(user)
        return answer("UNMASK")(system, user)
    r = row(bucket=mr.MASKED_BUCKET, status="existing", dos_process_entities="93464")
    state = mr.review_row(r, mr.Deps(OPERATOR, tools, llm))
    assert state["decision"] == "KEEP MASKED" and "93,464 entities" in state["reason"] and "official record" in state["reason"]
    assert tools.queries == [] and calls == []
    assert mr.banned_words(state["reason"]) == []


def test_few_dos_entities_leave_the_normal_review_and_reach_the_prompt():
    tools, prompts = FakeTools(), []
    def llm(system, user):
        prompts.append(user)
        return answer("KEEP MASKED")(system, user)
    r = row(bucket=mr.MASKED_BUCKET, status="existing", dos_process_entities="7", list_kind="management_office")
    assert mr.review_row(r, mr.Deps(OPERATOR, tools, llm))["decision"] == "KEEP MASKED"
    assert tools.queries and "Masked list record:" in prompts[0] and "kind=management_office" in prompts[0]
    assert "DOS" in mr.SYSTEM


def test_a_few_hundred_dos_entities_are_not_enough_to_skip_the_review():
    # one operator with hundreds of LLCs can use its own office as the process address, so the count alone is not enough
    r = row(bucket=mr.MASKED_BUCKET, status="existing", dos_process_entities="350")
    assert not mr.dos_keeps_masked(r, mr.Limits()) and mr.dos_keeps_masked({**r, "dos_process_entities": "1000"}, mr.Limits())


def test_a_proposed_row_with_many_dos_entities_becomes_a_mask_for_a_person_to_approve():
    state = mr.review_row(row(dos_process_entities="93464"), mr.Deps(HUB, FakeTools(), None))
    assert state["decision"] == "MASK" and "93,464 entities" in state["reason"] and "DOS records show" in state["reason"]
    assert mr.dos_decision(row(dos_process_entities="999"), mr.Limits()) == ""
    assert mr.dos_decision(row(), mr.Limits()) == ""                       # a row from the HPD scan has no DOS column


def test_min_nodes_skips_rows_with_few_landlord_nodes(tmp_path):
    src, out = tmp_path / "in.csv", tmp_path / "out.csv"
    src.write_text("bucket,address,zip,graph_nodes,decision,reason\n"
                   f"{mr.MASKED_BUCKET},1 A ST,10001,2,,\n{mr.MASKED_BUCKET},2 B ST,10002,8,,\n")
    fake = lambda r: {"decision": "KEEP MASKED", "reason": "ok", "signals": mr.Signals(), "evidence": []}   # noqa: E731
    counts = mr.review_file(src, out, mr.Deps(None), min_nodes=6, runner=fake)
    assert counts == {"KEEP MASKED": 1}
    rows = list(__import__("csv").DictReader(out.open()))
    assert [r["decision"] for r in rows] == ["", "KEEP MASKED"]
