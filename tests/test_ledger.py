import json

import pytest

from watchline.pr.ledger import Ledger, LedgerError


def add(ledger, **over):
    base = dict(kind="hpd_role", claim="HPD lists X as head officer of Y.", role="ownership", tier="strong",
                source="HPD registration 1", query_id="Q-x", lots=("1",), in_ad=("1",))
    base.update(over)
    return ledger.add(**base)


def test_ids_run_in_order():
    ledger = Ledger()
    assert add(ledger).id == "E001"
    assert add(ledger).id == "E002"


def test_no_source_is_rejected():
    with pytest.raises(LedgerError):
        add(Ledger(), source=" ")


def test_in_ad_must_be_subset_of_lots():
    with pytest.raises(LedgerError):
        add(Ledger(), lots=("1",), in_ad=("2",))


def test_llm_item_needs_support_that_exists():
    ledger = Ledger()
    first = add(ledger)
    with pytest.raises(LedgerError):
        add(ledger, made_by="llm")
    with pytest.raises(LedgerError):
        add(ledger, made_by="llm", supports=("E999",))
    assert add(ledger, kind="merge", made_by="llm", supports=(first.id,)).supports == ("E001",)


def test_bad_values_are_rejected():
    for field, value in (("kind", "gossip"), ("tier", "huge"), ("role", "x"), ("made_by", "bot")):
        with pytest.raises(LedgerError):
            add(Ledger(), **{field: value})


def test_to_json_round_trips():
    ledger = Ledger()
    add(ledger)
    data = json.loads(ledger.to_json())
    assert data[0]["id"] == "E001" and data[0]["lots"] == ["1"]


def test_new_fields_default_to_none():
    item = add(Ledger())
    assert (item.level, item.capacity, item.as_of, item.status, item.outcome) == (None, None, None, None, None)
    assert json.loads(Ledger().to_json()) == []


def test_link_fields_are_validated():
    ledger = Ledger()
    item = add(ledger, level=3, capacity="financing", as_of="2022-08-05", status="historical")
    assert (item.level, item.capacity, item.as_of, item.status) == (3, "financing", "2022-08-05", "historical")
    for bad in ({"level": 5}, {"level": 0}, {"capacity": "landlord"}, {"status": "old"}):
        with pytest.raises(LedgerError):
            add(Ledger(), **bad)


def test_a_check_needs_an_outcome_and_only_a_check_has_one():
    ledger = Ledger()
    item = add(ledger, kind="check", role="context", tier="none", outcome="none_found")
    assert item.outcome == "none_found"
    with pytest.raises(LedgerError):
        add(Ledger(), kind="check", role="context", tier="none")
    with pytest.raises(LedgerError):
        add(Ledger(), outcome="found")
    with pytest.raises(LedgerError):
        add(Ledger(), kind="check", role="context", tier="none", outcome="missing")


def test_new_fields_reach_the_json():
    ledger = Ledger()
    add(ledger, level=2, capacity="operator", status="current")
    row = json.loads(ledger.to_json())[0]
    assert row["level"] == 2 and row["capacity"] == "operator" and row["status"] == "current" and row["outcome"] is None
