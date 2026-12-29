"""Research in the graph (specs/research-agent.md, step 4): run once, stored in the state, replayed into every rebuilt ledger,
and a court order counts only after the reviewer says so."""

import json

from tests.fakes import fake_cypher, fake_sql, fake_watchline_sql, load_fixture
from tests.test_levels import CORES, FOOTPRINTS
from tests.test_research_agent import JUDGE, Script, Tools, answer, fetch, search
from watchline.pr.analysis import Decisions, Runners, analyze
from watchline.pr.graph import build_nodes, decisions_from, route_after_pause
from watchline.pr.levels import PairLink, level_of

CASE = "case9_10594-1"
URL = "https://www.nycourts.gov/case/1"
PAGE = "The Court appoints Ian Lagowitz as receiver of the premises at 2322 Grand Concourse, Bronx, effective June 1, 2025."
CLAIM = {"entity": "IAN LAGOWITZ", "text": "Ian Lagowitz was appointed receiver", "url": URL,
         "passage": "appoints Ian Lagowitz as receiver of the premises", "capacity": "receiver"}


def runners():
    fx = load_fixture(CASE)
    fx["footprints"] = FOOTPRINTS
    return fx, Runners(fake_cypher(fx), fake_sql(fx), fake_watchline_sql(fx))


class Counting(Script):
    pass


def drive(tmp_path, replies=(), research="default", research_on=True):
    fx, r = runners()
    agent = Counting(search(), fetch(), answer(CLAIM))
    backend = (Tools(pages={URL: PAGE}), agent, JUDGE("supported")) if research == "default" else research
    queue, asked = list(replies), []

    def ask(shown):
        asked.append(shown)
        return queue.pop(0)

    nodes = build_nodes(r, ask, None, backend)
    state = {"portfolio_id": fx["portfolio_id"], "ad": str(fx["ad"]), "run_id": "t", "out_dir": str(tmp_path / "out"), "answers": [],
             "cluster": list(CORES[CASE]), "research_on": research_on}
    state.update(nodes["analyze"](state))
    state.update(nodes["research"](state))
    for _ in range(10):
        state.update(nodes["pause_check"](state))
        if route_after_pause(state) == "finish":
            break
    for name in ("finish", "write_report", "verify", "render_html"):
        state.update(nodes[name](state))
    return state, asked, tmp_path / "out", agent, nodes


def test_research_runs_once_and_its_items_are_in_the_ledger_and_the_run_folder(tmp_path):
    state, asked, out, agent, nodes = drive(tmp_path, [2])
    r = state["research"]
    assert r["budget"].startswith("1 of 12 searches, 1 of 20 fetches")
    assert r["questions"][0]["id"] == "R1" and r["questions"][0]["outcome"] == "found"
    ledger = json.loads((out / "ledger.json").read_text())
    kinds = {i["kind"] for i in ledger}
    assert {"lead", "check"} <= kinds and any(i["claim"].startswith("Research used ") for i in ledger)
    assert (out / "research" / "questions.json").exists() and json.loads((out / "research" / "sources.json").read_text())[0]["url"] == URL
    calls = len(agent.prompts)
    again = nodes["research"](state)   # a second pass (a resume) finds the stored result and asks nothing
    assert "research" not in again and len(agent.prompts) == calls


def test_a_court_order_from_an_official_site_pauses_and_a_no_keeps_it_a_lead(tmp_path):
    state, asked, out, *_ = drive(tmp_path, [2])
    court = [x for x in asked if x["trigger"] == "court_order"]
    assert len(court) == 1 and "IAN LAGOWITZ" in court[0]["question"] and URL in court[0]["question"] and "Read it first" in court[0]["question"]
    assert not [x for x in asked if x["trigger"] == "unverified_claim"]            # the same lead is not asked twice
    ledger = json.loads((out / "ledger.json").read_text())
    assert not any(i["claim"].startswith("a court order") for i in ledger) and state["verdict"]["level"] == 2


def test_a_yes_adds_a_level_2_link_that_cites_the_lead_and_keeps_the_receiver_capacity(tmp_path):
    state, asked, out, *_ = drive(tmp_path, [1])
    fx, r = runners()
    a = analyze(fx["portfolio_id"], fx["ad"], r, decisions_from(state["answers"]), CORES[CASE], research=tuple(state["research"]["items"]))
    link = next(l for l in a.levels.links if l.key == "order:IAN LAGOWITZ")
    assert link.level == 2 and link.corroborates and "confirmed by the reviewer" in link.text
    item = a.ledger.get(link.ids[0])
    assert item.kind == "lead" and item.capacity == "receiver" and item.level == 2


def test_a_confirmed_order_can_lift_a_weaker_level_to_2():
    core = ("a", "b", "c")
    weak = [PairLink(("a", "b"), 4, "node:1", "x"), PairLink(("b", "c"), 4, "node:1", "x")]
    order = [PairLink((x, y), 2, "order:P", "o") for x, y in (("a", "b"), ("a", "c"), ("b", "c"))]
    assert level_of(core, weak) == 4 and level_of(core, weak + order) == 2


def test_the_ledger_is_the_same_on_every_rebuild(tmp_path):
    state, *_ = drive(tmp_path, [2])
    fx, r = runners()
    rows = tuple(state["research"]["items"])
    one = analyze(fx["portfolio_id"], fx["ad"], r, Decisions(), CORES[CASE], research=rows)
    two = analyze(fx["portfolio_id"], fx["ad"], r, Decisions(), CORES[CASE], research=rows)
    assert one.ledger.to_json() == two.ledger.to_json()


def test_no_research_flag_no_cluster_or_no_backend_changes_nothing(tmp_path):
    state, asked, *_ = drive(tmp_path, [], research_on=False)
    assert "research" not in state or not state["research"]
    state, asked, out, *_ = drive(tmp_path, [], research=None)
    assert state["research"]["items"] == [] and "not set up" in state["research"]["skipped"]
    assert not (out / "research").exists()


def test_the_saved_files_hold_no_searched_address(tmp_path):
    state, asked, out, agent, _ = drive(tmp_path, [2])
    fx, r = runners()
    a = analyze(fx["portfolio_id"], fx["ad"], r, Decisions(), CORES[CASE])
    private = {addr for addrs in list(a.hpd.addresses.values()) + list(a.hpd.manager_addresses.values()) for addr in addrs}
    shown_to_agent = " ".join(p[1] for p in agent.prompts)
    assert private and any(addr in shown_to_agent for addr in private)      # the agent was given them
    assert not any(addr in (out / "research" / "questions.json").read_text() + (out / "research" / "sources.json").read_text() for addr in private)


def test_a_docket_copy_lead_asks_the_court_order_question_worded_as_a_docket_copy_and_reads_as_one_in_the_report(tmp_path):
    url = "https://www.courtlistener.com/docket/73440104/fannie-mae-v-cap/"
    claim = {**CLAIM, "url": url}
    backend = (Tools(pages={url: PAGE}), Script(search(), fetch(url), answer(claim)), JUDGE("supported"))
    state, asked, out, *_ = drive(tmp_path, [1], research=backend)
    assert [x["trigger"] for x in asked] == ["court_order"] and "a copy of a court docket" in asked[0]["question"]
    html = (out / "report.html").read_text()
    assert "a copy of a court docket, not checked against the court&#39;s records" in html and "a court record archive" in html
    assert state["dropped"] == [] and state["verdict"]["level"] == 2


def test_addresses_in_the_report_are_clickable_links_and_other_text_stays_escaped():
    from watchline.pr.report_render import linkify
    out = str(linkify("Lead: https://www.courtlistener.com/docket/1/a-v-b/ (a court record archive). <b>x</b> & 'q'"))
    assert '<a href="https://www.courtlistener.com/docket/1/a-v-b/" target="_blank" rel="noopener noreferrer">https://www.courtlistener.com/docket/1/a-v-b/</a> (a court' in out
    assert "&lt;b&gt;x&lt;/b&gt;" in out and "<b>" not in out
    assert str(linkify("see https://a.example/x.")).endswith("</a>.")


def test_a_quoted_passage_with_wording_the_report_may_not_use_is_left_on_the_cited_page(tmp_path):
    url = "https://www.courtlistener.com/docket/9/x-v-y/"
    page = "The Court appoints Ian Lagowitz as receiver; the defendant owns the premises at 2322 Grand Concourse."
    claim = {**CLAIM, "url": url, "passage": "The Court appoints Ian Lagowitz as receiver; the defendant owns the premises"}
    backend = (Tools(pages={url: page}), Script(search(), fetch(url), answer(claim)), JUDGE("supported"))
    state, asked, out, *_ = drive(tmp_path, [1], research=backend)
    html = (out / "report.html").read_text()
    assert state["dropped"] == [] and "(the passage is on the cited page)" in html


OPERATOR_CLAIM = {"entity": "IAN LAGOWITZ", "url": URL, "passage": "appoints Ian Lagowitz as receiver of the premises", "capacity": "operator"}


def test_an_official_record_naming_an_operator_pauses_with_a_date_reminder_and_a_yes_adds_a_record_link(tmp_path):
    backend = (Tools(pages={URL: PAGE}), Script(search(), fetch(URL), answer(OPERATOR_CLAIM)), JUDGE("supported"))
    state, asked, out, *_ = drive(tmp_path, [1], research=backend)
    court = [x for x in asked if x["trigger"] == "court_order"]
    assert len(court) == 1 and "court record on an official site" in court[0]["question"]
    assert "Check its date too" in court[0]["question"] and not [x for x in asked if x["trigger"] == "unverified_claim"]
    fx, r = runners()
    a = analyze(fx["portfolio_id"], fx["ad"], r, decisions_from(state["answers"]), CORES[CASE], research=tuple(state["research"]["items"]))
    link = next(l for l in a.levels.links if l.key == "record:IAN LAGOWITZ")
    assert link.level == 2 and "a court record on an official site, confirmed by the reviewer" in link.text


def test_the_receiver_order_pause_also_carries_the_date_reminder(tmp_path):
    state, asked, out, *_ = drive(tmp_path, [2])
    assert "Check its date too" in [x for x in asked if x["trigger"] == "court_order"][0]["question"]
