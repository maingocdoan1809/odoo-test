"""The whole chain on a sale-order-like form: real 17+ view XML -> parse_arch -> Intent / FormSim / Shadow / Odoo.click.
Only Odoo itself is faked: fields_get, onchange, name_search and search_count answer the way Odoo does for these records."""
from unittest.mock import MagicMock

import pytest

from oqa.odoo import meta
from oqa.odoo.formsim import FormSim
from oqa.run import repair
from oqa.ui.errors import ProductDefect, ScriptError, ToolError
from oqa.ui.intent import Intent
from oqa.ui.session import Odoo
from oqa.ui.shadow import Shadow
from oqa.ui.widgets import Form

ARCH = """<form>
 <header>
  <button name="action_confirm" string="Confirm" type="object" invisible="state not in ['draft', 'sent']"/>
  <button name="action_cancel" string="Cancel" type="object" invisible="state not in ['draft', 'sent', 'sale']"/>
  <field name="state" widget="statusbar"/>
 </header>
 <sheet>
  <group>
   <field name="partner_id" domain="[('customer_rank', '&gt;', 0)]" readonly="state in ['sale', 'done', 'cancel']" required="1"/>
   <field name="pricelist_id" invisible="not partner_id" readonly="state != 'draft'"/>
   <field name="payment_term_id" invisible="state == 'cancel'"/>
   <field name="client_order_ref"/>
  </group>
  <notebook>
   <page string="Other Info" name="other_information" invisible="state == 'cancel'">
    <group><field name="origin" invisible="state == 'draft'"/><field name="discount_pct" invisible="not partner_id or state != 'draft'"/></group>
   </page>
  </notebook>
 </sheet>
</form>"""
STATES = [["draft", "Quotation"], ["sent", "Quotation Sent"], ["sale", "Sales Order"], ["cancel", "Cancelled"]]
INFO = {
    "state": {"type": "selection", "string": "Status", "selection": STATES},
    "partner_id": {"type": "many2one", "string": "Customer", "relation": "res.partner"},
    "pricelist_id": {"type": "many2one", "string": "Pricelist", "relation": "product.pricelist"},
    "payment_term_id": {"type": "many2one", "string": "Payment Terms", "relation": "account.payment.term"},
    "client_order_ref": {"type": "char", "string": "Customer Reference"},
    "origin": {"type": "char", "string": "Source Document"},
    "discount_pct": {"type": "float", "string": "Discount %"},
}
VIEW = meta.parse_arch(ARCH, INFO, "form")
PARTNERS = {7: "Azure Interior", 8: "Blocked Co", 9: "Prospect Ltd"}


class SaleRpc:
    """Odoo's answers: choosing Azure fills pricelist and terms; choosing Blocked Co warns; Prospect has no customer rank."""
    user_context = {"lang": "en_US", "tz": "Europe/Brussels"}

    def __init__(self):
        self.calls = []

    def fields(self, model):
        return INFO

    def call(self, model, method, args=None, kwargs=None, write=False):
        self.calls.append((model, method, args, kwargs))
        if method == "onchange":
            payload, names = args[1], args[2]
            if not names:
                return {"value": {"state": "draft", "partner_id": False, "client_order_ref": False}}
            if names == ["partner_id"] and payload.get("partner_id") in (7, 8):
                answer = {"value": {"pricelist_id": {"id": 1, "display_name": "Public Pricelist"},
                                    "payment_term_id": {"id": 2, "display_name": "30 Days"}}}
                if payload["partner_id"] == 8:
                    answer["warning"] = {"title": "Warning for Blocked Co", "message": "Credit limit reached", "type": "dialog"}
                return answer
            return {}
        if method == "name_search":
            return [[i, n] for i, n in PARTNERS.items() if kwargs["name"].casefold() in n.casefold()]
        if method == "search_count":
            ids = [leaf[2] for leaf in args[0] if leaf[0] == "id"]
            return 0 if ids == [9] else 1
        if method == "read":
            return [{"state": "sale", "partner_id": [7, "Azure Interior"], "pricelist_id": [1, "Public Pricelist"],
                     "payment_term_id": [2, "30 Days"], "origin": "S-001", "client_order_ref": False, "discount_pct": 0.0}]
        raise AssertionError(f"unexpected call {method}")


def codes(found):
    return [f["code"] for f in found]


# ---- FormSim on the real view -------------------------------------------------------------------------------------

def test_the_real_view_gives_the_expressions_odoo_evaluates():
    fields = {f["name"]: f for f in VIEW["fields"]}
    assert fields["origin"]["invisible"] == "(state == 'draft') or (state == 'cancel')"          # the page's condition is merged in
    assert fields["partner_id"]["required"] == "1" and fields["partner_id"]["domain"] == "[('customer_rank', '>', 0)]"
    assert [b["name"] for b in VIEW["buttons"]] == ["action_confirm", "action_cancel"]


def test_a_quotation_is_filled_in_the_order_a_user_would_and_odoo_answers_for_every_module():
    sim = FormSim(SaleRpc(), "sale.order", VIEW).open()
    assert sim.values["state"] == "draft" and sim.state("pricelist_id", "invisible") is True      # no customer yet
    assert codes(sim.set("pricelist_id", "Public")) == ["set_hidden"]                           # a script setting it first is told
    out = sim.set("partner_id", "azure")
    assert out == [] and sim.values["partner_id"] == 7
    assert sim.values["pricelist_id"] == 1 and sim.names["product.pricelist", 1] == "Public Pricelist"
    assert sim.moved == {"pricelist_id", "payment_term_id"}
    assert sim.state("pricelist_id", "invisible") is False and sim.state("origin", "invisible") is True
    assert sim.domain_of("partner_id") == [["customer_rank", ">", 0]]
    assert sim.missing_required() == []


def test_a_customer_odoo_warns_about_and_a_customer_the_domain_does_not_offer_are_reported_not_raised():
    sim = FormSim(SaleRpc(), "sale.order", VIEW).open()
    blocked = sim.set("partner_id", "Blocked")
    assert codes(blocked) == ["onchange_warning"] and "Credit limit reached" in blocked[0]["message"]
    sim = FormSim(SaleRpc(), "sale.order", VIEW).open()
    prospect = sim.set("partner_id", "Prospect")
    assert codes(prospect) == ["not_selectable"] and "Prospect Ltd" in prospect[0]["message"]


def test_save_without_a_customer_is_what_forms_save_would_refuse():
    sim = FormSim(SaleRpc(), "sale.order", VIEW).open()
    assert [f["field"] for f in sim.missing_required()] == ["partner_id"]


def test_a_confirmed_order_is_read_and_its_customer_is_locked():
    sim = FormSim(SaleRpc(), "sale.order", VIEW, record_id=5).open()
    assert sim.state("partner_id", "readonly") is True and sim.state("origin", "invisible") is False
    assert codes(sim.set("partner_id", "Azure")) == ["set_readonly"]
    sim.set("client_order_ref", "PO-1")
    sent = [c for c in sim.rpc.calls if c[1] == "onchange"][-1][2][1]
    assert sent["client_order_ref"] == "PO-1" and sent["partner_id"] == 7 and "origin" not in sent and "state" not in sent   # edits only


# ---- the tool around a run ----------------------------------------------------------------------------------------

def make_odoo(state_label, *, plan, shown=None):
    """The real Odoo/Form code on a stubbed page: only the browser and Odoo's answers are fake."""
    o = object.__new__(Odoo)
    o.rpc, o.model, o.profile = SaleRpc(), "sale.order", "salesman"
    o.current, o.log, o.step_progress = {"n": 1}, {"steps": []}, None
    o.intent = Intent(plan)
    o._form_meta = lambda: VIEW
    o.page = MagicMock(url="http://odoo/odoo/action-1/5")
    o.scope, o.visible, o.shot, o.settle, o.where = MagicMock(return_value=o.page), MagicMock(return_value=[]), MagicMock(), MagicMock(), MagicMock(return_value={})
    o.diagnose = MagicMock(return_value={"controls": []})
    o.notebook = MagicMock()
    o.notebook.reveal.return_value = False
    o.form = Form(o)
    o.form.values = lambda: {"state": state_label, "partner_id": "Azure Interior", **(shown or {})}
    o.form.record_id = lambda: 5
    return o


def test_a_field_the_testcase_requires_on_a_quotation_but_the_view_hides_is_a_fail_with_the_expression():
    o = make_odoo("Quotation", plan={"expected_fields": {1: ["origin"]}})
    with pytest.raises(ProductDefect) as caught:
        o.form.widget("origin", for_read=True)
    reason = caught.value.proof["reason"]
    assert "Source Document" not in reason and "'origin'" in reason and "(state == 'draft') or (state == 'cancel')" in reason
    assert "state='draft'" in reason and "salesman" in reason and caught.value.proof["step"] == "1"


def test_the_same_field_in_a_step_that_names_it_as_a_precondition_is_a_script_problem():
    o = make_odoo("Quotation", plan={"expected_fields": {1: ["origin"]}, "when": {1: {"state": "sale"}}})
    with pytest.raises(ScriptError, match="state is 'draft' on screen but the testcase states 'sale'"):
        o.form.widget("origin", for_read=True)


def test_a_field_nobody_requires_keeps_the_ordinary_tool_error():
    o = make_odoo("Quotation", plan={"expected_fields": {1: ["client_order_ref"]}})
    with pytest.raises(ToolError) as caught:
        o.form.widget("origin", for_read=True)
    assert not isinstance(caught.value, ProductDefect) and "not visible" in str(caught.value)


def test_a_locked_customer_the_testcase_wants_changed_is_a_fail():
    o = make_odoo("Sales Order", plan={"input_fields": {1: ["partner_id"]}})
    o.visible = MagicMock(return_value=[MagicMock(get_attribute=MagicMock(return_value="o_field_widget o_readonly_modifier"))])
    with pytest.raises(ProductDefect, match="read-only"):
        o.form.widget("partner_id")


def test_the_confirm_button_the_testcase_requires_is_a_fail_on_a_confirmed_order_and_a_script_problem_when_the_state_is_unset():
    o = make_odoo("Sales Order", plan={"required_buttons": {1: ["action_confirm"]}})
    with pytest.raises(ProductDefect, match="Button 'action_confirm'.*state not in"):
        o.click(name="action_confirm")
    o = make_odoo("Sales Order", plan={"required_buttons": {1: ["Confirm"]}, "when": {1: {"state": "draft"}}})
    with pytest.raises(ScriptError, match="state is 'sale'"):
        o.click(name="action_confirm")
    o = make_odoo("Sales Order", plan={})
    with pytest.raises(ToolError) as caught:
        o.click(name="action_confirm")
    assert not isinstance(caught.value, ProductDefect) and "Live view condition" in str(caught.value)


def test_a_step_that_hits_the_defect_ends_as_fail_and_the_result_is_confirmed_without_the_agent():
    o = make_odoo("Sales Order", plan={"required_buttons": {1: ["action_confirm"]}})
    o.log = {"steps": []}
    o.current = None
    with pytest.raises(ProductDefect) as caught:
        with o.step(1, "Confirm the quotation"):
            o.click(name="action_confirm")
    assert o.log["steps"][0]["status"] == "FAIL" and "action_confirm" in o.log["steps"][0]["error"]
    result = {"verdict": "FAIL", "error": f"ProductDefect: {caught.value}", "product_proof": caught.value.proof, "steps": o.log["steps"]}
    events = []

    def agent(*a, **kw):
        raise AssertionError("no agent for a view proof")

    assert repair.review(result, "code", 1, "p", agent, lambda n, d: events.append(n), can_repair=True,
                         expectations={1: "Confirm button is available"}) == (None, "")
    assert result["verdict_source"] == "view_proof" and "action_confirm" in result["agent_judgement"] and events == ["browser_verified"]


def test_shadow_follows_a_whole_form_fill_and_warns_only():
    o = make_odoo("Quotation", plan={})
    o.log = {"steps": []}
    o.current = {"n": 2}
    shown = {"state": "Quotation", "partner_id": "Blocked Co", "pricelist_id": "Wholesale", "payment_term_id": "30 Days"}
    o.form.values = lambda: dict(shown)
    o.form.record_id = lambda: None                      # a new quotation
    o.page.url = "http://odoo/odoo/action-1/new"
    o.shadow = Shadow(o)
    o.shadow.after_set("partner_id", "Blocked")
    found = {f["code"]: f for f in o.log["findings"]}
    assert set(found) == {"onchange_warning", "onchange_drift"} and found["onchange_drift"]["field"] == "pricelist_id"
    assert found["onchange_drift"]["expected"] == "Public Pricelist" and found["onchange_drift"]["actual"] == "Wholesale"
    assert o.current["findings"] == o.log["findings"] and all(f["step"] == 2 for f in o.log["findings"])
    shown["partner_id"] = ""
    o.shadow.sim.values["partner_id"] = False
    o.shadow.before_save()
    assert o.log["findings"][-1]["code"] == "required_missing" and o.log["findings"][-1]["field"] == "partner_id"
