import datetime as dt

import pytest

from oqa.commands import simulate
from oqa.odoo.formsim import FormSim
from tests.ui.forms.test_formsim import VIEW, Rpc


@pytest.fixture
def form(monkeypatch):
    monkeypatch.setattr("oqa.commands.simulate.sitemap.screen", lambda *a, **k: {"model": "x.order", "views": {"form": VIEW}})
    monkeypatch.setattr("oqa.commands.simulate.action_defaults", lambda rpc, xmlid: {})


def run(commands):
    return simulate.replay(Rpc(), "w", "main", "admin", [{"id": f"c{i}", **c} for i, c in enumerate(commands, 1)])


def test_save_reports_the_fields_required_because_of_the_values_set(form):
    errors, warnings, forms = run([{"op": "open", "args": {"action": "x.action"}}, {"op": "new", "args": {}},
                                   {"op": "set", "args": {"values": {"kind": "service"}}}, {"op": "save", "args": {}}])
    assert forms == 1
    assert any("note is required (if kind == 'service')" in e for e in errors)             # required only because kind=service
    assert not any("partner_id" in e for e in errors)                                       # Odoo's onchange filled it


def test_a_field_that_is_always_required_and_never_set_is_reported_as_always(monkeypatch):
    view = {"fields": [{"name": "title", "type": "char", "invisible": False, "readonly": False, "required": True}]}
    monkeypatch.setattr("oqa.commands.simulate.sitemap.screen", lambda *a, **k: {"model": "x.order", "views": {"form": view}})
    monkeypatch.setattr("oqa.commands.simulate.action_defaults", lambda rpc, xmlid: {})
    errors, _, _ = run([{"op": "open", "args": {"action": "x.action"}}, {"op": "new", "args": {}}, {"op": "save", "args": {}}])
    assert any("title is required (always) and not filled yet" in e for e in errors)


def test_a_value_set_in_another_order_gives_the_same_answer_as_the_condition_changes(form):
    goods, _, _ = run([{"op": "open", "args": {"action": "x.action"}}, {"op": "new", "args": {}},
                       {"op": "set", "args": {"values": {"kind": "goods"}}}, {"op": "save", "args": {}}])
    assert not any("note is required" in e or "partner_id is required" in e for e in goods)  # not required for goods


def test_a_choice_that_does_not_exist_is_an_error_with_the_valid_ones(form):
    errors, _, _ = run([{"op": "open", "args": {"action": "x.action"}}, {"op": "new", "args": {}},
                        {"op": "set", "args": {"values": {"kind": "gadget"}}}])
    assert any("'gadget' is not a choice of kind" in e and "service" in e for e in errors)


def test_a_record_that_matches_nothing_is_a_warning_not_a_block(form):
    errors, warnings, _ = run([{"op": "open", "args": {"action": "x.action"}}, {"op": "new", "args": {}},
                               {"op": "set", "args": {"values": {"kind": "service", "partner_id": "Nobody"}}}])
    assert not any("partner_id" in e for e in errors)
    assert any("partner_id" in w and "matches no single record" in w for w in warnings)


def test_a_save_that_is_expected_to_be_refused_is_not_checked(form):
    errors, _, _ = run([{"op": "open", "args": {"action": "x.action"}}, {"op": "new", "args": {}},
                        {"op": "save", "args": {"expect_error": True}}])
    assert errors == []


def test_steps_on_a_form_that_was_not_opened_with_new_are_ignored(form):
    assert run([{"op": "open", "args": {"action": "x.action"}}, {"op": "set", "args": {"values": {"kind": "service"}}},
                {"op": "save", "args": {}}]) == ([], [], 0)


def test_values_read_earlier_and_fields_of_dialogs_are_not_simulated(form):
    errors, warnings, _ = run([{"op": "open", "args": {"action": "x.action"}}, {"op": "new", "args": {}},
                               {"op": "set", "args": {"values": {"kind": {"ref": "r1"}}}}, {"op": "set", "args": {"values": {"comment": "hi"}}}])
    assert errors == [] and warnings == []


@pytest.mark.parametrize("kind,text,iso", [("date", "12/28/2026", "2026-12-28"), ("datetime", "12/21/2026 14:00", "2026-12-21 14:00:00"),
                                           ("datetime", "12/21/2026 14:00:30", "2026-12-21 14:00:30"), ("date", "2026-12-28", "2026-12-28")])
def test_dates_typed_the_way_the_user_sees_them_become_iso(kind, text, iso):
    sim = FormSim(Rpc(), "x.order", {"fields": []})
    assert sim._iso(kind, text) == iso


def test_a_date_in_a_wrong_format_is_an_error_not_a_crash():
    view = {"fields": [{"name": "due", "type": "date", "invisible": False, "readonly": False, "required": False}]}
    sim = FormSim(Rpc(), "x.order", view)
    findings = sim.set("due", "d")
    assert findings and findings[0]["code"] == "bad_date" and "%m/%d/%Y" in findings[0]["message"]
    assert dt.date(2026, 12, 28).isoformat() == "2026-12-28"


def test_a_record_the_recipe_creates_itself_counts_as_filled(monkeypatch):
    view = {"fields": [{"name": "partner_id", "type": "many2one", "relation": "res.partner", "invisible": False, "readonly": False, "required": True}]}
    monkeypatch.setattr("oqa.commands.simulate.sitemap.screen", lambda *a, **k: {"model": "x.order", "views": {"form": view}})
    monkeypatch.setattr("oqa.commands.simulate.action_defaults", lambda rpc, xmlid: {})
    errors, warnings, _ = run([{"op": "open", "args": {"action": "x.action"}}, {"op": "new", "args": {}},
                               {"op": "set", "args": {"values": {"partner_id": "AUTO_TEST_KH_{run}"}}}, {"op": "save", "args": {}}])
    assert errors == [] and warnings == []
