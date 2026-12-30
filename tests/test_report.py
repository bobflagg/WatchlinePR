"""Report writer, verifier and HTML on the eight real fixtures, with a fake language model standing in for Claude."""

import json
import re

import pytest

from tests.fakes import fake_cypher, fake_sql, fake_watchline_sql, load_fixture
from tests.test_graph import drive
from watchline.pr.analysis import Runners, analyze
from watchline.pr.names import nice_case
from watchline.pr.report_facts import confidence, couldnt_confirm
from watchline.pr.report_verify import check, verify
from watchline.pr.report_writer import deterministic, draft, rewrite
from watchline.pr.rubric import Verdict

CASES = [
    "case1_40068-1", "case2_12250-1", "case3_67848-1", "case4_73276-1",
    "case5_9201-1", "case6_55513-1", "case7_53561-1", "case8_51746-1",
]


def analysis(case):
    fx = load_fixture(case)
    return analyze(fx["portfolio_id"], fx["ad"], Runners(fake_cypher(fx), fake_sql(fx), fake_watchline_sql(fx)))


@pytest.mark.parametrize("case", CASES)
def test_the_evidence_wording_passes_the_verifier_and_the_box_is_never_empty(case):
    a = analysis(case)
    reasons, box = deterministic(a.ledger, a.verdict), couldnt_confirm(a, a.ledger)
    assert reasons and box
    result = verify(reasons + box, a.ledger, a.verdict)
    assert result.dropped == [] and len(result.kept) == len(reasons) + len(box)
    assert all(s["cites"] for s in result.kept)


def test_the_verifier_rejects_what_the_evidence_does_not_support():
    a = analysis("case7_53561-1")
    ids = {i.kind: i.id for i in a.ledger.items}
    share = next(i for i in a.ledger.items if i.kind == "share" and "RECLAIM HDFC" in i.claim)

    def problems(text, cites=None):
        return check({"text": text, "cites": [share.id] if cites is None else cites}, a.ledger, a.verdict)

    assert problems("RECLAIM HDFC is the owner on record for 8 of the 10 lots in the district.") == []
    assert any("cites no evidence" in p for p in problems("RECLAIM HDFC holds 8 lots.", []))
    assert any("does not exist" in p for p in problems("RECLAIM HDFC holds 8 lots.", ["E999"]))
    assert any("names or words" in p for p in problems("Acme Holdings is the owner on record for 8 lots."))
    assert any("numbers" in p for p in problems("RECLAIM HDFC is the owner on record for 9 of the 10 lots."))
    assert any("wording" in p for p in problems("RECLAIM HDFC owns 8 of the 10 lots."))
    assert any("wording" in p for p in problems("RECLAIM HDFC is guilty of neglect."))
    assert any("different verdict" in p for p in problems("RECLAIM HDFC is part of a network of separate owners."))
    assert any("longer than" in p for p in problems(" ".join(["RECLAIM"] * 50)))


def test_a_rejected_sentence_gets_one_rewrite_then_is_dropped():
    a = analysis("case7_53561-1")
    share = next(i for i in a.ledger.items if i.kind == "share" and "RECLAIM HDFC" in i.claim)
    bad = {"id": "S1", "section": "reasons", "text": "Acme Holdings holds 8 lots.", "cites": [share.id], "origin": "llm"}
    good = lambda s, p: {**s, "text": "RECLAIM HDFC is the owner on record for 8 of the 10 lots in the district."}  # noqa: E731
    assert verify([bad], a.ledger, a.verdict, good).kept[0]["text"].startswith("RECLAIM HDFC")
    still_bad = lambda s, p: {**s, "text": "Acme Holdings holds 9 lots."}  # noqa: E731
    result = verify([bad], a.ledger, a.verdict, still_bad)
    assert result.kept == [] and result.dropped[0]["problems"]
    boom = lambda s, p: (_ for _ in ()).throw(RuntimeError("network"))  # noqa: E731
    assert verify([bad], a.ledger, a.verdict, boom).kept == []
    twice = verify([{**bad, "text": good(bad, 0)["text"]}, {**bad, "id": "S2", "text": good(bad, 0)["text"]}], a.ledger, a.verdict)
    assert len(twice.kept) == 1 and "repeats" in twice.dropped[0]["problems"][0]


def fake_llm(rows):
    calls = []

    def call(system, user):
        calls.append((system, user))
        return "Here you go:\n" + json.dumps(rows)

    call.calls = calls
    return call


def test_the_writer_drafts_from_the_model_and_the_prompt_carries_the_evidence():
    a = analysis("case7_53561-1")
    share = next(i for i in a.ledger.items if i.kind == "share" and "RECLAIM HDFC (HDFC)" in i.claim)
    llm = fake_llm([{"text": "RECLAIM HDFC is the owner on record for 8 of the 10 lots in the district.", "cites": [share.id]}])
    sentences = draft(llm, a.ledger, a.verdict)
    system, user = llm.calls[0]
    assert sentences[0]["origin"] == "llm" and sentences[0]["cites"] == [share.id]
    assert share.id in user and "IN DISTRICT" in user and "Never say \"owns\"" in system
    assert verify(sentences, a.ledger, a.verdict).kept


def test_the_rewrite_prompt_lists_the_problems():
    a = analysis("case7_53561-1")
    llm = fake_llm({"text": "x", "cites": ["E001"]})
    out = rewrite(llm, {"id": "S1", "section": "reasons", "text": "Acme owns it.", "cites": ["E038"]}, ["names missing"], a.ledger, a.verdict)
    assert out["origin"] == "llm-retry" and "names missing" in llm.calls[0][1]


@pytest.mark.parametrize("case", CASES)
def test_the_html_report_is_self_contained_and_complete(case, tmp_path):
    state, _, out = drive(case, [1, 1, 1] if case == "case7_53561-1" else [], tmp_path)
    html = (out / "report.html").read_text()
    assert "<script" not in html.lower() and "http://" not in html.replace("http://www.w3.org/2000/svg", "") and "https://" not in html
    verdict = state["verdict"]
    assert verdict["label"] in html and "What we couldn't confirm" in html and "<svg" in html
    n = verdict["district_lots"]
    assert html.count("<tr><td>") == n                      # one table row per building in the district
    ledger_ids = set(re.findall(r'<tr id="(E\d+)"', html))
    cited = set(re.findall(r'class="cite" href="#(E\d+)"', html))
    assert cited and cited <= ledger_ids                     # every citation links to an evidence row
    assert {"report.html", "ledger.json", "verdict.json"} <= set(state["files"])
    assert len(json.loads((out / "ledger.json").read_text())) == len(ledger_ids)


def test_html_escapes_names(tmp_path):
    a = analysis("case7_53561-1")
    from watchline.pr.report_render import render_html
    reasons = [{"id": "S1", "section": "reasons", "text": "A <b>bold</b> & claim", "cites": [a.ledger.items[0].id]}]
    html = render_html(a, a.verdict, a.ledger, reasons, [], [], "2026-12-22")
    assert "A &lt;b&gt;bold&lt;/b&gt; &amp; claim" in html and "<b>bold</b>" not in html


def test_the_graph_falls_back_when_the_model_fails(tmp_path):
    def broken(system, user):
        raise RuntimeError("no network")

    state, _, out = drive("case8_51746-1", [], tmp_path, llm=broken)
    assert state["writer"] == "ledger" and state["verified"] and (out / "report.html").exists()
    assert "RuntimeError: no network" in state["writer_error"]


def test_the_graph_uses_and_checks_the_model(tmp_path):
    a = analysis("case8_51746-1")
    share = next(i for i in a.ledger.items if i.kind == "share" and "RECLAIM ROUND II HDFC" in i.claim)
    rows = [
        {"text": "RECLAIM ROUND II HDFC is the owner on record for 4 of the 4 lots in the district.", "cites": [share.id]},
        {"text": "Maria Lopez controls all four buildings.", "cites": [share.id]},
    ]
    state, _, out = drive("case8_51746-1", [], tmp_path, llm=fake_llm(rows))
    texts = [s["text"] for s in state["verified"] if s["section"] == "reasons"]
    assert state["writer"] == "claude" and any("RECLAIM ROUND II HDFC" in t for t in texts)
    assert all("Lopez" not in t for t in texts) and any("Lopez" in d["text"] for d in state["dropped"])
    assert "Lopez" in (out / "report.html").read_text()      # shown only in the list of removed sentences


def test_confidence_labels():
    mk = lambda label, margin, n=10: Verdict(label, "", n, margin, {}, {}, (), ())  # noqa: E731
    assert confidence(mk("Held by one HDFC", 20.0)) == "Clear margin"
    assert confidence(mk("Held by one HDFC", 12.0)) == "Moderate margin"
    assert confidence(mk("Predominantly held by one HDFC", 0.0)) == "Close call"
    assert confidence(mk("Appears to have one owner", None, 2)) == "Based on only 2 buildings in the district"
    assert confidence(mk("Can't tell", 5.0)) == "Not enough to judge"


def test_nice_case():
    assert nice_case("100E 182ND STREET HOUSING DEVELOPMENT FUND CO INC") == "100E 182nd Street Housing Development Fund Co Inc"
    assert nice_case("UNIVERSAL HEIGHTS 18 LLC") == "Universal Heights 18 LLC"
    assert nice_case("2751 GRAND CONCOURSE BRONX") == "2751 Grand Concourse Bronx"


def test_a_capitalized_word_that_starts_a_sentence_is_not_a_name():
    a = analysis("case7_53561-1")
    share = next(i for i in a.ledger.items if i.kind == "share" and "SYCAMORE BIRCH" in i.claim)
    text = "SYCAMORE BIRCH MANAGEMENT LLC is the registered agent for 10 of the 10 lots. Shared management shows operation, not common ownership."
    assert check({"text": text, "cites": [share.id]}, a.ledger, a.verdict) == []
    assert any("Acme" in p for p in check({"text": "It is fine. The agent is Acme.", "cites": [share.id]}, a.ledger, a.verdict))


def test_a_rewrite_returned_as_a_list_is_accepted():
    a = analysis("case7_53561-1")
    llm = fake_llm([{"text": "fixed", "cites": ["E038"]}])
    out = rewrite(llm, {"id": "S1", "section": "reasons", "text": "x", "cites": ["E038"]}, ["p"], a.ledger, a.verdict)
    assert out["text"] == "fixed" and out["cites"] == ["E038"]


def test_link_map_shades_owner_boxes_by_deed_group():
    from watchline.pr.report_facts import link_map_svg
    a = analysis("case1_40068-1")
    assert len(a.deed_groups.groups) >= 2
    svg = link_map_svg(a)
    assert ", group 1" in svg and "Deed group 1:" in svg


def test_link_map_puts_each_agent_near_the_owners_it_serves():
    import re
    from watchline.pr.report_facts import link_map_svg
    a = analysis("case1_40068-1")
    svg = link_map_svg(a)
    ys = [int(y) for y in re.findall(r'<rect x="500" y="(\d+)"', svg)]
    assert ys == sorted(ys)          # one box per row, none overlapping


def test_a_long_name_in_capitals_is_squeezed_to_fit_its_box():
    import re
    from watchline.pr.report_facts import link_map_svg
    a = analysis("case1_40068-1")
    svg = link_map_svg(a)
    first_lines = re.findall(r'<text x="\d+" y="\d+" font-size="11.5" fill="#111"([^>]*)>([^<]+)</text>', svg)
    long_caps = [(attrs, name) for attrs, name in first_lines if sum(0.68 if c.isupper() else 0.55 for c in name) * 11.5 > 204]
    assert long_caps and all('textLength="204"' in attrs for attrs, _ in long_caps)
    assert any("FORDHAM BEDFORD" in name for _, name in first_lines)
