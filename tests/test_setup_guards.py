"""Session 20261205-085906-78b0: setup values that only Odoo refused, never-created customers, selection keys, row drops."""
from types import SimpleNamespace

import pytest

from oqa import flow
from oqa.odoo.rpc import RpcError
from oqa.run import lint, preflight
from oqa.ui import field_reasons
from oqa.ui.data import Data
from oqa.ui.embedded_controls import drop_row
from oqa.ui.errors import FixtureNeeded, ScriptError, ToolError
from oqa.ui.setup_values import check_values, refused

FIELDS = {
    "product.template": {"name": {"type": "char", "string": "Name"}, "type": {"type": "selection", "string": "Product Type",
                         "selection": [["consu", "Goods"], ["service", "Service"], ["combo", "Combo"]]}},
    "sale.order": {"partner_id": {"type": "many2one", "relation": "res.partner", "string": "Customer"}},
}


class Rpc:
    def fields(self, model):
        return FIELDS.get(model, {})

    def search_read(self, model, domain=None, fields=None, limit=80, order=None):
        return [{"id": 7, "display_name": "Công ty ABC"}]


def test_setup_values_name_real_fields_and_link_by_id():
    with pytest.raises(ScriptError, match="no field 'detailed_type'.*type \\(Product Type\\)"):
        check_values(Rpc(), "create", "product.template", {"name": "x", "detailed_type": "service"})
    with pytest.raises(ScriptError, match="partner_id links to res.partner and needs a record id"):
        check_values(Rpc(), "create", "sale.order", {"partner_id": "Công ty ABC"})
    check_values(Rpc(), "create", "sale.order", {"partner_id": 7})


def test_setup_create_reads_a_values_mapping_through_the_same_whitelist():
    calls = []
    rpc = Rpc()
    rpc.call = lambda model, method, args, **kwargs: calls.append((model, method, args)) or 7
    o = SimpleNamespace(rpc=rpc, in_setup=True, current=None, under_test=set(),
                        setup_allowed={("product.template", "create")}, log={"rpc_writes": []})
    data = Data(o, case="C1")
    assert data.create("product.template", {"name": "Service sample", "type": "service"}) == 7
    assert calls == [("product.template", "create", [{"name": "Service sample", "type": "service"}])]
    with pytest.raises(ToolError, match="was not approved"):
        data.create("res.partner", {"name": "Not approved"})


def test_odoo_refusals_of_setup_values_are_script_errors_but_access_errors_stay():
    def bad():
        raise RpcError('invalid input syntax for type integer: "Công ty ABC"')

    def denied():
        raise RpcError("AccessError: You are not allowed to create")

    with pytest.raises(ScriptError, match="Odoo refused the setup data.create"):
        refused(bad, "create", "sale.order")
    with pytest.raises(RpcError):
        refused(denied, "create", "sale.order")


def test_pick_with_relation_id_returns_the_record_id():
    data = Data(SimpleNamespace(rpc=Rpc(), log={}), case="C1")
    assert data.pick("res.partner", [], relation_id=True) == 7
    assert data.pick("res.partner", []) == "Công ty ABC"


class Form:
    def __init__(self, keys=None):
        self.o = SimpleNamespace(model="product.template", rpc=Rpc(), _form_meta=lambda: None,
                                 data=SimpleNamespace(_keys=keys or {}), setup_allowed=None, under_test=set())
        self.row_table = None


def test_selection_keys_become_the_labels_the_screen_shows():
    form = Form()
    assert field_reasons.selection_label(form, "type", "service") == "Service"
    assert field_reasons.selection_label(form, "type", "Service") == "Service"
    assert field_reasons.selection_label(form, "name", "service") == "service"


def test_a_run_key_nobody_created_is_a_setup_gap_with_the_screen_recipe():
    form = Form({"test customer": "AUTO_TEST_test-customer_C1_r1"})
    form.o.model = "sale.order"
    with pytest.raises(FixtureNeeded, match="no res.partner named .*data.key\\('test customer'\\).*create_related"):
        field_reasons.never_created(form, "partner_id", "AUTO_TEST_test-customer_C1_r1")
    field_reasons.never_created(form, "partner_id", "An existing customer")          # not a run key: plain UI error


def test_preflight_checks_setup_field_names():
    script = '''
def test(o, data):
    with o.setup():
        data.create("product.template", key="s", name=data.key("s"), detailed_type="service")
    with o.step(1, "x"):
        o.expect_visible(view="form")
'''
    blocker, _, problems = preflight.check(script, lambda xmlid: None, Rpc())
    assert blocker == "" and len(problems) == 1 and "detailed_type" in problems[0] and "type (Product Type)" in problems[0]


def test_record_numbers_of_one_run_are_refused():
    script = 'def test(o, data):\n    with o.step(1, "Back"):\n        o.back(label="S00176")\n        o.expect_visible(view="form")\n'
    assert any("S00176" in p and "record number" in p for p in lint.check(script))


@pytest.mark.parametrize(("source", "ref", "before", "aim"), [
    (4, 1, False, 2),     # up, after service A: enter the row below it (session B06 dropped it one row too high)
    (4, 1, True, 1),      # up, before: enter the reference row
    (1, 4, True, 3),      # down, before: enter the row above it
    (1, 4, False, 4),     # down, after: enter the reference row
])
def test_drop_row_follows_odoo_sortable_direction(source, ref, before, aim):
    assert drop_row(source, ref, before=before) == aim


def test_rerunning_a_pass_with_the_same_checks_requires_a_verdict(tmp_path, monkeypatch):
    from queue import Queue

    from tests.test_verdict_guards import _case
    sid = _case(tmp_path)
    script = 'def test(o, data):\n    with o.step(1, "Open"):\n        o.expect_visible(view="form")\n'
    runs = []

    class Browser:
        def __init__(self, *_args):
            pass

        def run(self, path, start):
            runs.append(start)
            return {"verdict": "PASS", "steps": [{"n": 1, "status": "PASS", "checks": [{"kind": "visible", "detail": "ok"}]}]}

        def inspect(self):
            return {}

        def close(self, **_kwargs):
            pass

    def ask(role, prompt, **kw):                         # the verifier keeps asking for another script
        return script + f'        o.expect_text("x{len(runs)}")\n'

    monkeypatch.setattr(flow, "LiveProc", Browser)
    monkeypatch.setattr(flow, "_replay_queue", Queue())
    result = flow.run_case(sid, "C1", ask=ask)
    assert len(runs) == 2 and result["verdict"] == "BLOCKED" and "Run budget" not in result["error"]


def test_selection_key_or_case_in_a_check_points_to_the_label():
    o = SimpleNamespace(model="account.move", where=lambda: {}, diagnose=lambda: {}, rpc=SimpleNamespace(fields=lambda m: {
        "state": {"type": "selection", "selection": [["draft", "Draft"], ["posted", "Posted"], ["cancel", "Cancelled"]]}}))
    with pytest.raises(ScriptError, match="shows .Posted.*equals=.Posted."):
        field_reasons.impossible_value(o, "state", "posted")
    field_reasons.impossible_value(o, "state", "Posted")


def test_totals_are_read_from_the_tax_totals_widget():
    from oqa.ui.totals import totals_cell
    cell = object()
    o = SimpleNamespace(scope=lambda: "page", visible=lambda selector, root, timeout=0: [cell] if "amount_total" in selector else [])
    form = SimpleNamespace(o=o)
    assert totals_cell(form, "amount_total") is cell and totals_cell(form, "amount_tax") is None
    script = '''
def test(o, data):
    o.open("sale.action_quotations_with_onboarding")
    o.new()
    with o.step(1, "Totals"):
        o.expect_field("amount_total", equals=198)
'''
    screen = {"model": "sale.order", "views": {"form": {"fields": [{"name": "tax_totals"}]}}}
    assert preflight.check(script, lambda xmlid: screen, Rpc()) == ("", None, [])


def test_field_hidden_for_good_by_the_profile_view_blocks_before_any_browser():
    script = '''
def test(o, data):
    o.open("sale.product_template_action")
    o.new()
    with o.step(1, "Attributes"):
        o.form.lines.add("attribute_line_ids", attribute_id="Color")
        o.expect_field("name", equals="x")
'''
    screen = {"model": "product.template", "views": {"form": {"fields": [
        {"name": "attribute_line_ids", "label": "Product Attributes", "invisible": "1"}, {"name": "name", "invisible": False}]}}}
    blocker, dependency, problems = preflight.check(script, lambda xmlid: screen, Rpc())
    assert "always hidden" in blocker and dependency == {"kind": "hidden", "field": "product.template.attribute_line_ids"}
