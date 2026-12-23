"""What a recipe may ask to be loaded, and whether its case can run beside others."""
import pytest

from oqa.recipe import data as plan
from oqa.recipe import scope

SLA = {"id": "sla", "model": "helpdesk.sla", "values": {"name": "x"}}


@pytest.mark.parametrize("data,wrong", [
    ({}, "data must be"), ({"sql": []}, "data must be"), ({"records": []}, "non-empty"), ({"records": [{"id": "a"}]}, "needs id, model"),
    ({"records": [{"id": "a b", "model": "x"}]}, "letters and digits"), ({"records": [SLA, SLA]}, "different from the ids"),
    ({"records": [{**SLA, "count": 0}]}, "count must"), ({"records": [{**SLA, "count": 2, "each": [{}]}]}, "instead of count"),
    ({"records": [{"id": "a", "model": "x", "values": {"f": {"record": "later"}}}]}, "listed before"),
    ({"records": [{"id": "a", "model": "x", "values": {"f": {"sql": "1"}}}]}, "is not a value"),
    ({"records": [{"id": "a", "model": "x", "values": {"when": "{month+0:0}"}}]}, "not a date"),
    ({"change": [{"model": "x", "values": {"a": 1}}]}, "needs domain"), ({"none": [{"model": "x", "domain": "all"}]}, "Odoo domain")])
def test_wrong_data_is_named(data, wrong):
    assert wrong in " ".join(plan.problems(data))


def test_good_data_and_its_summary():
    data = {"none": [{"model": "a", "domain": [["b.c", "=", 1]]}], "change": [{"model": "p", "domain": [["key", "=", "k"]], "values": {"value": "1"}}],
            "records": [SLA, {"id": "r", "model": "t", "values": {"s": {"record": "sla"}, "n": {"pick": "ticket", "domain": [], "field": "number", "unique": True}}, "each": [{"m": 1}, {"m": 2}]}],
            "fill": [{"model": "q", "domain": [], "values": {}, "page": 80, "over": 1}]}
    assert plan.problems(data) == []
    assert plan.summary(data) == {"helpdesk.sla": 1, "t": 2, "p (changed)": 1, "q (up to 80 more)": 1}


OWN = {"records": [{"id": "a", "model": "x", "values": {"name": "A{run}"}}]}


def recipe(data, *commands, **more):
    return {"data": data, "commands": [{"id": f"c{n}", "step": 1, "op": op, "args": args} for n, (op, args) in enumerate(commands)], **more}


@pytest.mark.parametrize("made,whole", [
    (recipe(None, ("expect.count", {"n": 1})), False),
    (recipe(OWN, ("open", {"action": "a.b"}), ("expect.record", {"text": "A{run}"}), ("row.open", {"text": "A{run}"}), ("expect.field", {"name": "x", "equals": 1})), False),
    (recipe(OWN, ("search", {"field": "name", "value": "A{run}"}), ("expect.count", {"n": 1})), False),
    (recipe(OWN, ("search", {"field": "name", "value": "A{run}"}), ("clear", {}), ("expect.count", {"n": 1})), True),
    (recipe(OWN, ("look", {"ask": "?"})), True),
    (recipe(OWN, ("search", {"field": "name", "value": "A"}), ("expect.count", {"n": 1})), True),
    (recipe({"records": [SLA]}, ("expect.record", {"text": "x"})), True),
    (recipe({**OWN, "none": [{"model": "x", "domain": []}]}, ("expect.record", {"text": "A{run}"})), True),
    (recipe(OWN, ("expect.record", {"text": "A{run}"}), handoff={"1": "drag"}), True)])
def test_a_case_that_may_count_other_records_is_found(made, whole):
    assert scope.whole(made) is whole
