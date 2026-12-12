"""A control the approved testcase requires but the view hides, locks or lacks is a FAIL proved from the view;
the same control hidden by a condition the script never set is a script problem; a control nobody requires keeps
the old behaviour (ui/intent.py)."""
from types import SimpleNamespace

import pytest

from oqa.run import preflight, repair
from oqa.run.taxonomy import classify
from oqa.ui import intent as intent_mod
from oqa.ui.errors import ExpectFailed, ProductDefect, ScriptError, SettingMissing, ToolError
from oqa.ui.intent import Intent, judge, same
from oqa.runner import plan_of

STATE = [["draft", "Draft"], ["sent", "Quotation Sent"], ["sale", "Sales Order"]]
MODEL_FIELDS = {"state": {"type": "selection", "selection": STATE}, "amount": {"type": "float"},
                "kind": {"type": "selection", "selection": [["a", "Alpha"], ["b", "Beta"]]},
                "discount": {"type": "float"}, "note": {"type": "char"}}


def make_o(*, step=1, view=(), buttons=(), values=None, model_fields=None, profile="sales"):
    return SimpleNamespace(
        current={"n": step}, model="sale.order", profile=profile,
        _form_meta=lambda: {"fields": list(view), "buttons": list(buttons)},
        rpc=SimpleNamespace(fields=lambda model: MODEL_FIELDS if model_fields is None else model_fields),
        form=SimpleNamespace(values=lambda: dict(values or {}), record_id=lambda: None),
        diagnose=lambda: {"snapshot": True})


def plan(**kw):
    return Intent({"expected_fields": {1: ["discount"]}, **kw})


# ---- the pure judgement -------------------------------------------------------------------------------------------

def test_same_compares_selection_by_key_or_label_and_empty_with_empty():
    assert same("Draft", "draft", STATE) and same("draft", "Draft", STATE) and not same("Sales Order", "draft", STATE)
    assert same("", False) and same(None, "") and not same("x", "")


def test_expression_true_with_every_stated_condition_met_is_a_defect():
    kind, why = judge("state != 'draft'", {"state": "sale"}, {})
    assert kind == "defect" and "state != 'draft'" in why and "state='sale'" in why


def test_expression_true_because_a_stated_condition_is_not_set_is_a_script_problem():
    kind, why = judge("kind != 'a'", {"kind": "b"}, {"kind": "a"}, {"kind": MODEL_FIELDS["kind"]["selection"]})
    assert kind == "script" and "kind is 'b'" in why and "'a'" in why


def test_stated_condition_that_is_met_does_not_excuse_the_expression():
    assert judge("kind != 'a'", {"kind": "a"}, {"kind": "a"})[0] == "unknown"       # not hidden by it at all
    kind, _ = judge("kind == 'a' and state != 'draft'", {"kind": "a", "state": "sale"}, {"kind": "a"})
    assert kind == "defect"


def test_unknown_names_or_a_false_expression_are_not_judged():
    assert judge("partner_id.country == 'x'", {}, {})[0] == "unknown"
    assert judge("state == 'cancel'", {"state": "draft"}, {})[0] == "unknown"
    assert judge("mystery and state", {"state": "sale"}, {})[0] == "unknown"


def test_raw_values_turn_what_the_screen_shows_into_what_the_view_expression_reads():
    o = make_o(values={"state": "Sales Order", "amount": "1,250.50", "note": "", "kind": "Beta"})
    values, selections = intent_mod.raw_values(o, "state == 'sale' and amount > 1000 and not note and kind == 'b'", {"kind": "b"})
    assert values["state"] == "sale" and values["amount"] == 1250.5 and values["note"] is False and values["kind"] == "b"
    assert selections["kind"] == MODEL_FIELDS["kind"]["selection"]
    assert judge("state == 'sale' and amount > 1000", values, {})[0] == "defect"


# ---- fields -------------------------------------------------------------------------------------------------------

def test_required_field_hidden_by_the_view_is_a_product_defect_with_proof():
    o = make_o(view=[{"name": "discount", "invisible": "state != 'draft'"}], values={"state": "Sales Order"})
    with pytest.raises(ProductDefect) as caught:
        plan().field(o, "discount", "invisible")
    proof = caught.value.proof
    assert isinstance(caught.value, ExpectFailed) and proof["kind"] == "invisible" and proof["control"] == "discount"
    assert proof["step"] == "1" and proof["expression"] == "state != 'draft'" and "state='sale'" in proof["reason"]
    assert "profile sales" in proof["reason"] and "requires" in str(caught.value)


def test_required_field_locked_by_the_view_is_a_product_defect():
    o = make_o(view=[{"name": "discount", "invisible": False, "readonly": "state == 'sale'"}], values={"state": "Sales Order"})
    with pytest.raises(ProductDefect, match="read-only"):
        plan().field(o, "discount", "readonly")


def test_field_hidden_by_a_condition_the_script_did_not_set_goes_back_to_the_script():
    o = make_o(view=[{"name": "discount", "invisible": "kind != 'a'"}], values={"kind": "Beta"})
    with pytest.raises(ScriptError, match="kind is 'b'.*states 'a'"):
        plan(when={1: {"kind": "a"}}).field(o, "discount", "invisible")


def test_a_field_nobody_requires_keeps_the_old_error_path():
    o = make_o(view=[{"name": "note", "invisible": "state != 'draft'"}], values={"state": "Sales Order"})
    plan().field(o, "note", "invisible")                    # no exception: the caller raises its usual ToolError
    plan().field(make_o(step=2, view=[{"name": "discount", "invisible": "state != 'draft'"}], values={"state": "Sales Order"}),
                 "discount", "invisible")                   # required in step 1 only


def test_an_expression_the_tool_cannot_evaluate_is_never_called_a_defect():
    o = make_o(view=[{"name": "discount", "invisible": "partner_id.country_id.code != 'VN'"}], values={})
    plan().field(o, "discount", "invisible")


def test_input_fields_count_as_required_too():
    o = make_o(view=[{"name": "note", "invisible": "state != 'draft'"}], values={"state": "Sales Order"})
    with pytest.raises(ProductDefect):
        Intent({"input_fields": {1: ["note"]}}).field(o, "note", "invisible")


def test_a_field_the_testcase_says_must_be_hidden_is_never_required_on_screen():
    o = make_o(view=[{"name": "discount", "invisible": "state != 'draft'"}], values={"state": "Sales Order"})
    Intent({"expected_fields": {1: ["discount"]}, "hidden_fields": {1: ["discount"]}}).field(o, "discount", "invisible")
    assert not Intent({"expected_fields": {1: ["discount"]}, "hidden_fields": {1: ["discount"]}}).requires_field(o, "discount")
    assert plan_of({"analysis": {"steps": [{"n": 1, "hidden": ["discount", "discount"]}]}})["hidden_fields"] == {1: ["discount"]}


def test_required_field_missing_from_the_view_but_on_the_model_is_a_product_defect():
    o = make_o(view=[{"name": "note"}])
    with pytest.raises(ProductDefect, match="has no field 'discount'") as caught:
        plan().absent(o, "discount")
    assert caught.value.proof["kind"] == "absent"
    plan().absent(o, "note")                                 # shown: nothing to say
    plan().absent(make_o(view=[{"name": "note"}], model_fields={"note": {}}), "discount")   # not on the model: a script error


def test_group_or_setting_hiding_a_required_field_is_a_defect_but_a_missing_module_stays_blocked():
    group = {"kind": "env", "message": "sale.order.discount is unavailable. Its group is 'Discounts'.",
             "dependency": {"kind": "group", "group": "sale.group_discount", "field": "sale.order.discount"}}
    with pytest.raises(ProductDefect, match="Discounts") as caught:
        plan().env_gap(make_o(), group)
    assert caught.value.proof["kind"] == "group"
    module = {"kind": "env", "message": "needs accountant", "dependency": {"kind": "module", "field": "sale.order.discount"}}
    plan().env_gap(make_o(), module)
    plan().env_gap(make_o(), {**group, "dependency": {**group["dependency"], "field": "sale.order.note"}})


# ---- buttons ------------------------------------------------------------------------------------------------------

def test_required_button_hidden_by_the_view_is_a_product_defect_matching_name_or_label():
    entry = {"name": "action_confirm", "label": "Confirm", "invisible": "state not in ('draft', 'sent')"}
    o = make_o(values={"state": "Sales Order"})
    for named in ("action_confirm", "confirm"):
        with pytest.raises(ProductDefect, match="Button 'action_confirm'"):
            Intent({"required_buttons": {1: [named]}}).button(o, "action_confirm", None, entry)
    Intent({"required_buttons": {1: ["action_cancel"]}}).button(o, "action_confirm", None, entry)   # another button
    Intent({"required_buttons": {2: ["action_confirm"]}}).button(o, "action_confirm", None, entry)   # another step


def test_required_button_hidden_by_an_unset_condition_goes_back_to_the_script():
    entry = {"name": "action_confirm", "label": "Confirm", "invisible": "state != 'draft'"}
    with pytest.raises(ScriptError, match="state is 'sale'"):
        Intent({"required_buttons": {1: ["action_confirm"]}, "when": {1: {"state": "draft"}}}).button(
            make_o(values={"state": "Sales Order"}), "action_confirm", None, entry)


# ---- wiring -------------------------------------------------------------------------------------------------------

def test_form_widget_raises_the_defect_for_a_required_hidden_field_and_the_tool_error_otherwise():
    from oqa.ui.widgets import Form
    base = make_o(view=[{"name": "discount", "invisible": "state != 'draft'"}, {"name": "note", "invisible": "state != 'draft'"}],
                  values={"state": "Sales Order"})
    base.intent = plan()
    base.scope = lambda: "page"
    base.page = "page"
    base.visible = lambda selector, root, timeout=0: []
    base.notebook = SimpleNamespace(reveal=lambda name: False)
    form = Form(base)
    with pytest.raises(ProductDefect):
        form.widget("discount")
    with pytest.raises(ToolError) as caught:
        form.widget("note")
    assert not isinstance(caught.value, ProductDefect)


def test_raise_gap_consults_the_intent_before_blocking():
    from oqa.ui import field_reasons
    gap = {"kind": "env", "message": "m", "dependency": {"kind": "setting", "setting": "Discounts", "field": "sale.order.discount"}}
    o = make_o()
    o.intent = plan()
    with pytest.raises(ProductDefect):
        field_reasons.raise_gap(o, gap)
    o.intent = Intent({})
    with pytest.raises(SettingMissing):
        field_reasons.raise_gap(o, gap)


def test_a_product_defect_is_a_fail_the_agent_cannot_repair_away():
    from oqa.run.case import VERDICT
    assert VERDICT["ProductDefect"] == "FAIL" and classify({"verdict": "FAIL"}) == "PRODUCT"
    proof = {"kind": "invisible", "control": "discount", "reason": "Field 'discount', which the testcase requires, is hidden", "step": "1"}
    result = {"verdict": "FAIL", "error": "ProductDefect: x", "product_proof": proof, "steps": [{"n": 1, "status": "FAIL"}]}
    events = []

    def never(*a, **kw):
        raise AssertionError("the agent must not be asked about a provable FAIL")

    out = repair.review(result, "code", 1, "prompt", never, lambda name, data: events.append((name, data)),
                        can_repair=True, audit_context="ctx", expectations={1: "Discount is shown"})
    assert out == (None, "") and result["verified_evidence"] == "FAILED_STEP" and result["verdict_source"] == "view_proof"
    assert "VERDICT FAIL" in result["agent_judgement"] and events[0][1]["source"] == "view_proof"


# ---- preflight and plan -------------------------------------------------------------------------------------------

class Rpc:
    def fields(self, model):
        return {"discount": {"string": "Discount", "type": "float"}, "name": {"string": "Name", "type": "char"}}

    def search_read(self, *a, **kw):
        return []

    def call(self, *a, **kw):
        return []


SCRIPT = '''
def test(o, data):
    o.open("sale.action_orders")
    o.new()
    with o.step(1, "Discount"):
        o.form.set(discount=10)
        o.expect_field("name", equals="x")
'''


def test_preflight_lets_a_required_field_the_view_lacks_reach_the_screen():
    screen = {"model": "sale.order", "views": {"form": {"fields": [{"name": "name", "invisible": False}]}}}
    blocker, _, problems = preflight.check(SCRIPT, lambda xmlid: screen, Rpc())
    assert problems and "discount" in problems[0]                       # nobody requires it: a script problem, as before
    assert preflight.check(SCRIPT, lambda xmlid: screen, Rpc(), intent=Intent({"input_fields": {1: ["discount"]}})) == ("", None, [])


def test_preflight_does_not_block_a_required_field_the_view_hides_for_good():
    screen = {"model": "sale.order", "views": {"form": {"fields": [{"name": "discount", "invisible": "1"}, {"name": "name"}]}}}
    blocker, dependency, _ = preflight.check(SCRIPT, lambda xmlid: screen, Rpc())
    assert "always hidden" in blocker
    assert preflight.check(SCRIPT, lambda xmlid: screen, Rpc(), intent=Intent({"input_fields": {1: ["discount"]}})) == ("", None, [])
    other = Intent({"input_fields": {2: ["discount"]}})                 # required in another step only
    blocker, dependency, problems = preflight.check(SCRIPT, lambda xmlid: screen, Rpc(), intent=other)
    assert not blocker and dependency is None and "hidden field" in problems[0] and "name (name)" in problems[0]


def test_preflight_corrects_button_visibility_arguments_before_running():
    source = SCRIPT.replace('o.form.set(discount=10)', 'o.expect_visible(field="action_confirm")')
    form = {"fields": [{"name": "name"}], "buttons": [{"name": "action_confirm"}]}
    screen = {"model": "sale.order", "views": {"form": form}}
    blocker, dependency, problems = preflight.check(source, lambda xmlid: screen, Rpc())
    assert not blocker and dependency is None
    assert len(problems) == 1 and "o.expect_visible(button='action_confirm')" in problems[0]
    assert preflight.check(source.replace('field="action_confirm"', 'button="action_confirm"'),
                           lambda xmlid: screen, Rpc()) == ("", None, [])


def test_plan_carries_what_the_analysis_requires_per_step():
    case = {"analysis": {"steps": [
        {"n": 1, "fields": ["amount_total"], "inputs": ["discount", "discount"], "buttons": ["action_confirm"],
         "when": {"state": "draft"}},
        {"n": 2}]}}
    built = plan_of(case)
    assert built["input_fields"] == {1: ["discount"]} and built["required_buttons"] == {1: ["action_confirm"]}
    assert built["when"] == {1: {"state": "draft"}} and built["expected_fields"] == {1: ["amount_total"]}
    seen = Intent(built)
    assert seen.requires_field(make_o(step=1), "discount") and seen.requires_field(make_o(step=1), "amount_total")
    assert not seen.requires_field(make_o(step=2), "discount") and not seen.requires_field(SimpleNamespace(current=None), "discount")


def test_analysis_keeps_only_well_formed_intent_keys():
    from oqa.analyze import normalize_intent
    step = {"n": 1, "inputs": ["discount", " ", "discount", {"x": 1}], "buttons": "action_confirm", "hidden": ["note"],
            "when": {"state": "draft", "": 1, "a": [1]}}
    normalize_intent(step)
    assert step == {"n": 1, "inputs": ["discount"], "hidden": ["note"], "when": {"state": "draft"}}
    bare = {"n": 2, "inputs": [], "when": "draft"}
    normalize_intent(bare)
    assert bare == {"n": 2}


def test_the_agent_prompts_tell_the_same_rule_the_tool_applies():
    from oqa.run import prompts
    fix = (prompts.PROMPTS / "fix.md").read_text(encoding="utf-8")
    api = (prompts.PROMPTS / "api.md").read_text(encoding="utf-8")
    analyze = (prompts.PROMPTS / "analyze.md").read_text(encoding="utf-8")
    assert "ProductDefect" in fix and "FAIL is final" in fix and "Form simulation warnings" in fix and "never work around" in fix
    assert "ProductDefect" in api
    assert all(f'"{key}"' in analyze for key in ("inputs", "buttons", "hidden", "when"))


def test_new_works_on_a_session_without_a_shadow_and_resets_one_that_has_it():
    from unittest.mock import MagicMock
    from oqa.ui.session import Odoo
    o = object.__new__(Odoo)
    o.visible, o.shot, o._wait_view, o.diagnose, o.page = (MagicMock() for _ in range(5))
    o.visible.return_value = [MagicMock()]
    o.new()                                                   # the class default is no shadow
    o.shadow = MagicMock()
    o.new()
    o.shadow.reset.assert_called_once_with()
