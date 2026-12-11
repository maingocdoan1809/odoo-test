"""The intent and the form simulation on a real DOM shaped like Odoo 17's form, driven by the real Odoo/Form code in Chromium.
Only the server is faked: the page is static HTML, and Odoo's metadata and onchange answers come from a stub."""
import os

import pytest

from oqa.ui.errors import ProductDefect, ScriptError, ToolError
from oqa.ui.session import Odoo
from tests.test_form_realistic import VIEW, SaleRpc

playwright = pytest.importorskip("playwright.sync_api")

HTML = """<body><div class="o_form_view">
 <div class="o_form_statusbar"><button name="action_cancel" type="button">Cancel</button></div>
 <div class="o_field_widget o_field_selection" name="state"><select><option value='"draft"'>Quotation</option>
   <option value='"sale"' selected>Sales Order</option></select></div>
 <div class="o_field_widget o_field_many2one o_readonly_modifier" name="partner_id"><span>Azure Interior</span></div>
 <div class="o_field_widget o_field_char" name="client_order_ref"><input value="PO-1"></div>
</div></body>"""


@pytest.fixture()
def page():
    with playwright.sync_playwright() as p:
        options = [{}, {"channel": "msedge"}, {"channel": "chrome"}, {"executable_path": os.environ.get("OQA_TEST_CHROMIUM", "/opt/pw-browsers/chromium"),
                                                                     "args": ["--no-sandbox"]}]
        for option in options:
            try:
                browser = p.chromium.launch(**option)
                break
            except Exception:
                continue
        else:
            pytest.skip("no browser to launch")
        page = browser.new_page()
        page.set_default_timeout(2000)
        page.set_content(HTML)
        yield page
        browser.close()


def odoo(page, tmp_path, plan):
    o = Odoo(page, SaleRpc(), evidence_dir=tmp_path / "evidence", plan=plan)
    o.model = "sale.order"
    o._form_meta = lambda: VIEW
    o.profile = "salesman"
    o.form.record_id = lambda: 5
    o.current = {"n": 1, "evidence": [], "checks": []}
    return o


def test_the_form_values_read_from_the_dom_evaluate_the_views_expressions(page, tmp_path):
    o = odoo(page, tmp_path, {})
    assert o.form.values() == {"state": '"sale"', "partner_id": "Azure Interior", "client_order_ref": "PO-1"}
    from oqa.ui.intent import raw_values
    values, _ = raw_values(o, "state in ['sale', 'done'] and partner_id", {})
    assert values["state"] == "sale"                                       # the JSON-quoted option value is the key


def test_a_required_field_the_view_hides_on_a_sales_order_is_a_fail_proved_on_the_real_page(page, tmp_path):
    o = odoo(page, tmp_path, {"expected_fields": {1: ["discount_pct"]}})
    with pytest.raises(ToolError) as plain:                                # not required: the ordinary error
        odoo(page, tmp_path, {}).form.widget("discount_pct", for_read=True)
    assert not isinstance(plain.value, ProductDefect)
    o.form.values = lambda: {"state": "Sales Order", "partner_id": "Azure Interior"}      # keep the page, label as the user reads it
    page.evaluate("document.querySelector('[name=partner_id]').remove()")
    with pytest.raises(ProductDefect) as caught:
        o.form.widget("discount_pct", for_read=True)
    assert "state != 'draft'" in caught.value.proof["reason"] and "state='sale'" in caught.value.proof["reason"]


def test_a_locked_customer_the_testcase_wants_edited_is_a_fail_and_an_unset_condition_is_a_script_problem(page, tmp_path):
    with pytest.raises(ProductDefect, match="read-only") as caught:
        odoo(page, tmp_path, {"input_fields": {1: ["partner_id"]}}).form.widget("partner_id")
    assert caught.value.proof["kind"] == "readonly" and "state in ['sale', 'done', 'cancel']" in caught.value.proof["expression"]
    with pytest.raises(ScriptError, match="state is 'sale' on screen but the testcase states 'draft'"):
        odoo(page, tmp_path, {"input_fields": {1: ["partner_id"]}, "when": {1: {"state": "draft"}}}).form.widget("partner_id")
    odoo(page, tmp_path, {"input_fields": {1: ["client_order_ref"]}}).form.widget("client_order_ref")      # editable: fine


def test_the_confirm_button_is_absent_from_a_confirmed_order_and_the_testcase_requires_it(page, tmp_path):
    o = odoo(page, tmp_path, {"required_buttons": {1: ["action_confirm"]}})
    with pytest.raises(ProductDefect, match="Button 'action_confirm'") as caught:
        o.click(name="action_confirm")
    assert "state not in" in caught.value.proof["reason"]
    with pytest.raises(ToolError, match="Live view condition"):            # the same click when nothing requires it
        odoo(page, tmp_path, {}).click(name="action_confirm")
    odoo(page, tmp_path, {"required_buttons": {1: ["action_cancel"]}}).click(name="action_cancel")         # visible: clicked


def test_a_step_around_the_defect_fails_with_a_screenshot_of_the_form(page, tmp_path):
    o = odoo(page, tmp_path, {"required_buttons": {1: ["action_confirm"]}})
    o.current = None
    with pytest.raises(ProductDefect):
        with o.step(1, "Confirm the quotation"):
            o.click(name="action_confirm")
    step = o.log["steps"][0]
    assert step["status"] == "FAIL" and step["evidence"] and step["evidence"][-1]["path"].endswith(".png")
