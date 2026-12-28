"""The graph's nodes (plain functions, run here without langgraph) and the compiled graph (needs langgraph installed)."""

import json

import pytest

from tests.fakes import fake_cypher, fake_sql, fake_watchline_sql, load_fixture
from watchline.pr.analysis import Decisions, Runners, analyze, apply_merges, cached_runners
from watchline.pr.graph import build_nodes, decisions_from, payload, read_reply, route_after_pause
from watchline.pr.pause_check import find_pauses
from watchline.pr.rubric import CANT_TELL, MOSTLY_HDFC, NETWORK, ONE_HDFC, ONE_OWNER
from watchline.pr.terminal import ask_terminal, render


def runners_for(case):
    fx = load_fixture(case)
    return fx, Runners(fake_cypher(fx), fake_sql(fx), fake_watchline_sql(fx))


def drive(case, replies, tmp_path, llm=None):
    """Run the nodes in order, the way the graph does, answering questions from `replies` (a list of choice numbers or dicts)."""
    fx, runners = runners_for(case)
    asked = []
    queue = list(replies)

    def ask(shown):
        asked.append(shown)
        return queue.pop(0)

    nodes = build_nodes(runners, ask, llm)
    state = {"portfolio_id": fx["portfolio_id"], "ad": str(fx["ad"]), "run_id": "t", "out_dir": str(tmp_path / "out"), "answers": []}
    state.update(nodes["analyze"](state))
    for _ in range(10):
        state.update(nodes["pause_check"](state))
        if route_after_pause(state) == "finish":
            break
    for name in ("finish", "write_report", "verify", "render_html"):
        state.update(nodes[name](state))
    return state, asked, tmp_path / "out"


@pytest.mark.parametrize("case,label", [
    ("case1_40068-1", NETWORK), ("case3_67848-1", ONE_OWNER), ("case8_51746-1", ONE_HDFC),
])
def test_cases_without_a_pause_run_straight_through(case, label, tmp_path):
    state, asked, out = drive(case, [], tmp_path)
    assert asked == [] and state["status"] == "done" and state["verdict"]["label"] == label
    ledger = json.loads((out / "ledger.json").read_text())
    assert ledger and json.loads((out / "verdict.json").read_text())["label"] == label


def test_case7_asks_one_question_and_records_the_answer(tmp_path):
    state, asked, out = drive("case7_53561-1", [{"number": 1, "note": "close call is fine"}], tmp_path)
    assert len(asked) == 1 and asked[0]["trigger"] == "margin" and "0 points" in asked[0]["question"]
    assert [c["number"] for c in asked[0]["choices"]] == [1, 2]
    assert state["verdict"]["label"] == MOSTLY_HDFC and any("Close call" in n for n in state["verdict"]["notes"])
    ledger = json.loads((out / "ledger.json").read_text())
    human = [i for i in ledger if i["kind"] == "human_answer"]
    assert len(human) == 1 and "close call is fine" in human[0]["claim"] and human[0]["made_by"] == "human"
    assert set(human[0]["supports"]) <= {i["id"] for i in ledger}


def test_the_answer_cant_tell_changes_the_label(tmp_path):
    state, asked, _ = drive("case7_53561-1", [2], tmp_path)     # a bare number is a valid reply
    assert state["verdict"]["label"] == CANT_TELL and "too uncertain to call" in state["verdict"]["detail"]


def test_a_bad_reply_is_asked_again_with_a_message(tmp_path):
    state, asked, _ = drive("case7_53561-1", ["x", 9, 1], tmp_path)
    assert len(asked) == 3 and "error" not in asked[0] and "not a choice number" in asked[1]["error"] and "no choice 9" in asked[2]["error"]
    assert state["verdict"]["label"] == MOSTLY_HDFC


def test_an_answered_question_is_not_asked_twice(tmp_path):
    fx, runners = runners_for("case7_53561-1")
    nodes = build_nodes(runners, lambda shown: 1)
    state = {"portfolio_id": fx["portfolio_id"], "ad": "86", "out_dir": str(tmp_path), "answers": []}
    state.update(nodes["pause_check"](state))
    assert state["status"] == "asking" and len(state["answers"]) == 1
    state.update(nodes["pause_check"](state))
    assert state["status"] == "ready" and len(state["answers"]) == 1


def test_decisions_come_from_stored_answers():
    answers = [{"effect": "merge", "names": ["A LLC", "B LLC"]}, {"effect": "count_as_network", "names": []}, {"effect": "keep", "names": []}]
    assert decisions_from(answers) == Decisions(hdfc_llc_as_network=True, merges=(("A LLC", "B LLC"),))


def test_counting_hdfc_llc_lots_as_network_raises_the_network_share():
    fx, runners = runners_for("case1_40068-1")
    runners = cached_runners(runners)
    base = analyze(fx["portfolio_id"], fx["ad"], runners)
    changed = analyze(fx["portfolio_id"], fx["ad"], runners, Decisions(hdfc_llc_as_network=True))
    assert round(base.shares.network_share * 57) == 53 and round(changed.shares.network_share * 57) == 54


def test_a_reviewer_merge_joins_two_owners_and_is_in_the_ledger():
    fx, runners = runners_for("case4_73276-1")
    runners = cached_runners(runners)
    merged = analyze(fx["portfolio_id"], fx["ad"], runners, Decisions(merges=(("1699 TOPPING AVE LLC", "222 - 226 ECHO PLACE LLC"),)))
    assert [(e.name, e.count) for e in merged.shares.entities] == [("1699 TOPPING AVE LLC", 2)]
    assert any(i.kind == "merge" and i.made_by == "human" for i in merged.ledger.items)


def test_terminal_shows_the_evidence_and_rejects_bad_input():
    fx, runners = runners_for("case7_53561-1")
    a = analyze(fx["portfolio_id"], fx["ad"], runners)
    shown = payload(find_pauses(a.verdict, a.shares, a.resolved, a.ledger)[0])
    text = render(shown)
    assert "Evidence:" in text and "1. Keep the verdict" in text and "2. Report" in text
    typed = iter(["0", "abc", "2", "my note"])
    out = []
    reply = ask_terminal(shown, read=lambda prompt: next(typed), write=out.append)
    assert reply == {"number": 2, "note": "my note"} and any("Please type one of" in line for line in out)


def test_read_reply_accepts_numbers_and_dicts():
    fx, runners = runners_for("case7_53561-1")
    a = analyze(fx["portfolio_id"], fx["ad"], runners)
    pause = find_pauses(a.verdict, a.shares, a.resolved, a.ledger)[0]
    assert read_reply(1, pause) == (1, "") and read_reply({"number": "2", "note": "n"}, pause) == (2, "n")
    assert isinstance(read_reply(7, pause), str) and isinstance(read_reply(None, pause), str)


def test_the_compiled_graph_pauses_and_resumes(tmp_path):
    pytest.importorskip("langgraph")
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command

    from watchline.pr.graph import build_graph

    fx, runners = runners_for("case7_53561-1")
    graph = build_graph(runners, InMemorySaver())
    config = {"configurable": {"thread_id": "t1"}}
    result = graph.invoke({"portfolio_id": fx["portfolio_id"], "ad": "86", "run_id": "t1", "out_dir": str(tmp_path / "o"), "answers": []}, config)
    (interrupt,) = result["__interrupt__"]
    assert interrupt.value["trigger"] == "margin"
    result = graph.invoke(Command(resume={"number": 1, "note": "fine"}), config)
    assert result["status"] == "done" and result["verdict"]["label"] == MOSTLY_HDFC
    assert (tmp_path / "o" / "ledger.json").exists()


def test_the_compiled_graph_runs_a_clean_case_without_asking(tmp_path):
    pytest.importorskip("langgraph")
    from langgraph.checkpoint.memory import InMemorySaver

    from watchline.pr.graph import build_graph

    fx, runners = runners_for("case8_51746-1")
    graph = build_graph(runners, InMemorySaver())
    result = graph.invoke({"portfolio_id": fx["portfolio_id"], "ad": "86", "run_id": "t2", "out_dir": str(tmp_path / "o"), "answers": []},
                          {"configurable": {"thread_id": "t2"}})
    assert "__interrupt__" not in result and result["verdict"]["label"] == ONE_HDFC


def drive_cluster(case, core, replies, tmp_path):
    fx, runners = runners_for(case)
    queue = list(replies)
    nodes = build_nodes(runners, lambda shown: queue.pop(0), None)
    state = {"portfolio_id": fx["portfolio_id"], "ad": str(fx["ad"]), "run_id": "t", "out_dir": str(tmp_path / "out"), "answers": [],
             "cluster": list(core)}
    state.update(nodes["analyze"](state))
    for _ in range(10):
        state.update(nodes["pause_check"](state))
        if route_after_pause(state) == "finish":
            break
    for name in ("finish", "write_report", "verify", "render_html"):
        state.update(nodes[name](state))
    return state, tmp_path / "out"


def test_a_cluster_run_reports_a_level_with_party_dates_and_checks(tmp_path):
    from tests.test_levels import CORES
    state, out = drive_cluster("case9_10594-1", CORES["case9_10594-1"], [], tmp_path)
    v = state["verdict"]
    assert v["level"] == 2 and v["label"].startswith("Level 2") and v["party"]
    html = (out / "report.html").read_text()
    assert "Level 2 of 4" in html and "Who the buildings share" in html and "receivership orders" in html and "not checked" in html
    assert "unrelated" not in html.replace("does not show the buildings are unrelated", "")
    assert state["dropped"] == [] or all("level" not in p for d in state["dropped"] for p in d["problems"])


def test_a_cluster_report_is_about_the_core_buildings_only(tmp_path):
    from tests.test_levels import CORES
    state, out = drive_cluster("case9_10594-1", CORES["case9_10594-1"], [], tmp_path)
    html = (out / "report.html").read_text()
    assert "Buildings in this cluster (3)" in html and "shown as context (6)" in html
    reasons = [s for s in state["verified"] if s["section"] == "reasons"]
    assert reasons and all("buildings)" in s["text"] or "building)" in s["text"] for s in reasons)
    assert not any("lots." in s["text"] and "citywide" not in s["text"] for s in reasons)   # no portfolio-wide agent-office counts


def test_the_cluster_link_map_shows_all_district_lots_and_marks_the_cluster(tmp_path):
    from tests.test_levels import CORES
    _, out = drive_cluster("case9_10594-1", CORES["case9_10594-1"], [], tmp_path)
    html = (out / "report.html").read_text()
    svg = html[html.index("<svg"):html.index("</svg>")]
    assert " of 9" in svg and "in cluster)" in svg and 'stroke-width="4"' in svg
    assert "the level applies to those buildings only" in html



def test_the_model_sees_only_the_evidence_a_cluster_level_rests_on(tmp_path):
    from tests.test_levels import CORES
    seen = {}

    def llm(system, user):
        seen["user"] = user
        return "[]"

    fx, runners = runners_for("case9_10594-1")
    nodes = build_nodes(runners, lambda s: 1, llm)
    state = {"portfolio_id": fx["portfolio_id"], "ad": str(fx["ad"]), "run_id": "t", "out_dir": str(tmp_path / "o"), "answers": [],
             "cluster": list(CORES["case9_10594-1"])}
    nodes["write_report"](state)
    assert "nearby buildings only" in seen["user"] and "owner companies hold the latest deeds" not in seen["user"]
    assert "district lots in this portfolio" not in seen["user"]
