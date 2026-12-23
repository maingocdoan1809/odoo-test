"""The intent and the form simulation on a real DOM shaped like Odoo 17's form, driven by the real Odoo/Form code in Chromium.
Only the server is faked: the page is static HTML, and Odoo's metadata and onchange answers come from a stub."""
import datetime as dt
import os

import pytest

from oqa.ui.errors import ExpectFailed, ProductDefect, ScriptError, ToolError
from oqa.ui.session import Odoo
from tests.ui.forms.test_form_realistic import VIEW, SaleRpc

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


def test_dropdown_evidence_lists_missing_choices_in_a_failed_check(page, tmp_path):
    page.set_content("""<div class="o_form_view">
      <div class="o_field_widget" name="carrier_id">
        <select><option value="">Choose</option><option value="1">Hải Vân</option>
          <option value="2">Sông Hồng</option></select>
      </div></div>""")
    o = odoo(page, tmp_path, {})
    with o.step(1):
        assert o.expect_options("carrier_id", equals=["Sông Hồng", "Hải Vân"]) == ["Hải Vân", "Sông Hồng"]
    with pytest.raises(ExpectFailed, match="Bắc Hà") as failed, o.step(2):
        o.expect_options("carrier_id", equals=["Hải Vân", "Sông Hồng", "Bắc Hà"])
    assert failed.value.actual == ["Hải Vân", "Sông Hồng"]


def test_compact_replay_keeps_check_results_and_screenshots_of_failures(page, tmp_path):
    page.set_content(HTML)
    o = odoo(page, tmp_path, {})
    o.compact_evidence = True
    with o.step(1) as passed:
        o.expect_field("client_order_ref", equals="PO-1")
    assert passed["checks"] and not passed["evidence"]
    with pytest.raises(ExpectFailed), o.step(2) as failed:
        o.expect_field("client_order_ref", equals="PO-2")
    assert any(not evidence["ok"] for evidence in failed["evidence"])


def test_many2many_tag_equality_accepts_an_exact_list_of_labels(page, tmp_path):
    page.set_content("""<div class="o_form_view">
      <div class="o_field_widget o_field_many2many_tags" name="tags">
        <span class="o_tag">Hà Nội</span><span class="o_tag">Đà Nẵng</span>
      </div></div>""")
    o = odoo(page, tmp_path, {})
    with o.step(1):
        assert o.expect_field("tags", equals=["Đà Nẵng", "Hà Nội"]) == ["Hà Nội", "Đà Nẵng"]
    with pytest.raises(ExpectFailed), o.step(2):
        o.expect_field("tags", equals=["Hà Nội"])


def test_the_form_values_read_from_the_dom_evaluate_the_views_expressions(page, tmp_path):
    o = odoo(page, tmp_path, {})
    assert o.form.values() == {"state": '"sale"', "partner_id": "Azure Interior", "client_order_ref": "PO-1"}
    from oqa.ui.intent import raw_values
    values, _ = raw_values(o, "state in ['sale', 'done'] and partner_id", {})
    assert values["state"] == "sale"                                       # the JSON-quoted option value is the key


def test_embedded_column_checks_are_scoped_to_the_named_table(page, tmp_path):
    page.set_content("""<div class="o_form_view">
        <div class="o_field_widget o_field_x2many_list" name="lines">
          <table><thead><tr><th data-name="qty">Quantity</th><th data-name="discount" hidden>Discount</th></tr></thead></table>
        </div>
        <div class="o_field_widget o_field_x2many_list" name="other">
          <table><thead><tr><th data-name="discount">Discount</th></tr></thead></table>
        </div></div>""")
    o = odoo(page, tmp_path, {})
    o.expect_column("discount", table="lines", visible=False)
    o.expect_column("discount", table="other")
    with pytest.raises(ExpectFailed, match="lines.discount"):
        o.expect_column("discount", table="lines")


def test_remove_embedded_row_uses_the_verified_index_without_fuzzy_text(page, tmp_path):
    page.set_content("""<div class="o_form_view">
      <div class="o_field_widget o_field_x2many_list" name="lines">
        <table><tbody>
          <tr class="o_data_row"><td name="name">Item A</td><td class="o_list_record_remove"><button onclick="this.closest('tr').remove()">Remove</button></td></tr>
          <tr class="o_data_row"><td name="name">Item B</td><td class="o_list_record_remove"><button onclick="this.closest('tr').remove()">Remove</button></td></tr>
        </tbody></table>
      </div></div>""")
    o = odoo(page, tmp_path, {})
    with pytest.raises(ToolError, match="2 rows.*unique cell label"):
        o.form.lines.remove("lines", "Item")
    o.expect_line("lines", row=1, name="Item B")
    o.form.lines.remove("lines", row=1)
    o.expect_line("lines", row=0, name="Item A")
    assert o.form.lines.count("lines") == 1


def test_combined_product_description_remains_a_visible_row_identifier(page, tmp_path):
    page.set_content("""<div class="o_form_view">
      <div class="o_field_widget o_field_x2many_list" name="lines">
        <table><tbody>
          <tr class="o_data_row o_selected_row"><td name="product_id">
            <div class="o_field_product_label_section_and_note_cell">
              <input value="Delivery service">
              <button class="fa-bars" onclick="this.nextElementSibling.hidden = false">Description</button>
              <textarea hidden></textarea>
            </div>
          </td><td class="o_list_record_remove"><button onclick="this.closest('tr').remove()">Remove</button></td></tr>
          <tr class="o_data_row"><td name="product_id">Other service</td></tr>
        </tbody></table>
      </div></div>""")
    o = odoo(page, tmp_path, {})
    o.form.lines.set("lines", row=0, name="Evening delivery")
    assert page.locator("textarea").input_value() == "Evening delivery"
    o.expect_line("lines", row=0, name="Evening delivery")
    o.form.lines.remove("lines", "Evening delivery")
    assert o.form.lines.rows("lines") == [["Other service"]]


def test_total_alias_reveals_the_tab_that_contains_its_widget(page, tmp_path):
    page.set_content("""<div class="o_form_view"><div class="o_field_widget" name="tax_totals" hidden>
      <table><tbody><tr><td class="o_list_monetary"><span>125.00</span></td></tr></tbody></table>
    </div></div>""")
    o = odoo(page, tmp_path, {})
    revealed = []

    def reveal(field):
        revealed.append(field)
        page.locator('[name="tax_totals"]').evaluate("(widget) => { widget.hidden = false; }")
        return True

    o.notebook.reveal = reveal
    o.expect_field("amount_untaxed", equals=125)
    assert revealed == ["tax_totals"]


def test_date_checks_accept_typed_dates_in_the_active_language(page, tmp_path):
    from oqa.ui.data import Data

    page.set_content('<div class="o_form_view"><div name="start" class="o_field_widget"><input value="12/18/2026"></div></div>')
    o = odoo(page, tmp_path, {})
    o.data = Data(o)
    o.data._lang = {"date_format": "%m/%d/%Y", "time_format": "%H:%M:%S"}
    assert o.expect_field("start", equals=dt.date(2026, 12, 18)) == "12/18/2026"
    with pytest.raises(ExpectFailed):
        o.expect_field("start", equals=dt.date(2026, 12, 19))


def test_consecutive_dates_can_be_entered_when_a_tooltip_covers_the_second_input(page, tmp_path):
    page.set_content("""<dialog open><label>Start<input></label><label>End<input></label></dialog>
        <script>
        const [start, end] = document.querySelectorAll('input');
        start.onclick = () => {
            const rect = end.getBoundingClientRect();
            const tooltip = document.createElement('div');
            tooltip.className = 'o-tooltip';
            Object.assign(tooltip.style, {position: 'fixed', left: rect.x+'px', top: rect.y+'px',
                                          width: rect.width+'px', height: rect.height+'px'});
            document.querySelector('dialog').append(tooltip);
        };
        </script>""")
    page.locator("input").first.click()  # reproduce the hover overlay left by the first field
    form = odoo(page, tmp_path, {}).form
    for label, date in (("Start", "12/12/2026"), ("End", "12/21/2026")):
        form._date(page.locator("label").filter(has_text=label), date, "date")
    assert page.locator("dialog").is_visible()
    assert page.locator("input").evaluate_all("inputs => inputs.map(i => i.value)") == ["12/12/2026", "12/21/2026"]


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


def test_button_lookup_batches_labels_on_long_lists(page, tmp_path, monkeypatch):
    from oqa.ui.controls import button_context, matching_buttons
    o = Odoo(page, SaleRpc(), evidence_dir=tmp_path)
    page.set_content("<button>Other</button>" * 250 +
                     '<button aria-label="Kanban View" title="Change View">Dạng   thẻ</button>')
    page.evaluate("""() => {
        const controller = {action: {id: 5, res_model: 'sale.order'}, view: {type: 'list'}};
        window.odoo = {__WOWL_DEBUG__: {root: {env: {services: {action: {currentController: controller}}}}}};
    }""")
    reads = []
    get_attribute = playwright.Locator.get_attribute

    def counted(self, name, **kwargs):
        reads.append(name)
        return get_attribute(self, name, **kwargs)

    monkeypatch.setattr(playwright.Locator, "get_attribute", counted)
    context = button_context(o, "click", {"label": "Kanban View button"}, {"label": "Kanban View"})
    assert context["label"] == "Dạng thẻ" and context["aria"] == "Kanban View"
    assert len(reads) < 10
    for label in ("change VIEW", " DẠNG thẻ "):
        assert len(matching_buttons(o, page, label=label, timeout=0)) == 1


def test_button_context_requires_missing_original_and_unique_enabled_replacement(page, tmp_path):
    from oqa.ui.controls import button_context
    o = Odoo(page, SaleRpc(), evidence_dir=tmp_path)
    page.evaluate("""() => {
        const controller = {action: {id: 5, res_model: 'sale.order'}, view: {type: 'form'}};
        window.odoo = {__WOWL_DEBUG__: {root: {env: {services: {action: {currentController: controller}}}}}};
    }""")
    before, after = {"label": "Confrim order"}, {"name": "action_confirm"}
    button = '<button name="action_confirm">Confirm</button>'
    page.set_content(button)
    context = button_context(o, "click", before, after)
    assert context["model"] == "sale.order" and context["label"] == "Confirm"
    for html in (button + button, button + "<button>Confrim order</button>", button.replace("<button ", "<button disabled ")):
        page.set_content(html)
        assert button_context(o, "click", before, after) is None
    page.set_content(button + '<div class="modal"><div class="modal-content"><h2 class="modal-title">Invoice</h2>'
                     '<div class="modal-footer">' + button + '</div></div></div>')
    dialog = button_context(o, "dialog.click", {**before, "section": "footer"}, {"section": "footer", "label": "Confirm"})
    assert dialog["dialog"] == "Invoice" and dialog != context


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


STATUSBAR = """<body><div class="o_form_view"><div class="o_field_widget o_field_statusbar" name="state">
 <div class="o_statusbar_status" role="radiogroup">
  <button class="o_arrow_button" role="radio" aria-checked="false">Sales Order</button>
  <button class="o_arrow_button o_arrow_button_current" role="radio" aria-checked="true" disabled>Quotation</button>
 </div></div></div></body>"""


def test_a_statusbar_reads_as_its_current_stage_not_as_every_stage_of_the_bar(page, tmp_path):
    """Seen on a new order of the oqa_logic_lab module: the text of all stages ("Done Confirmed Draft") never matched the
    key in `state == 'draft'`, so a field hidden in draft ended as a tool error instead of the FAIL the testcase proves."""
    page.set_content(STATUSBAR)
    o = odoo(page, tmp_path, {})
    assert o.form.values() == {"state": "Quotation"}
    from oqa.ui.intent import raw_values
    values, _ = raw_values(o, "state == 'draft'", {})
    assert values["state"] == "draft"


NOTEBOOK = """<body><div class="o_form_view"><div class="o_notebook">
 <ul class="o_notebook_headers"><li><a class="nav-link active" role="tab" name="lines" aria-selected="true">Lines</a></li>
  <li><a class="nav-link" role="tab" name="billing" aria-selected="false">Billing</a></li></ul>
 <div id="page"><div class="o_field_widget o_field_x2many" name="line_ids"><table><tr class="o_data_row"><td>row</td></tr></table></div></div>
</div></div><script>
const page = document.getElementById('page'), tabs = [...document.querySelectorAll('[role=tab]')];
const LINES = page.innerHTML, BILLING = '<div class="o_field_widget o_required_modifier" name="po_ref"><input value=""></div>';
tabs.forEach(tab => tab.addEventListener('click', () => {
  tabs.forEach(t => { t.classList.toggle('active', t === tab); t.setAttribute('aria-selected', t === tab); });
  page.innerHTML = tab.getAttribute('name') === 'billing' ? BILLING : LINES; }));
</script></body>"""
PAGES = {"notebooks": [{"name": "", "label": "", "invisible": False, "pages": [
    {"name": "lines", "label": "Lines", "fields": [{"name": "line_ids"}], "notebooks": []},
    {"name": "billing", "label": "Billing", "fields": [{"name": "po_ref"}], "notebooks": []}]}]}


def test_a_field_state_and_a_table_on_a_closed_tab_open_that_tab_instead_of_reading_it_as_hidden(page, tmp_path):
    """Seen on oqa_logic_lab: `expect_field_state("po_ref", required=True)` on the Billing tab reported "not visible" (a false FAIL)
    because Odoo renders only the active tab, and `lines.add` failed after a field of another tab had been set."""
    page.set_content(NOTEBOOK)
    o = odoo(page, tmp_path, {})
    o._form_meta = lambda: PAGES
    assert o.expect_field_state("po_ref", required=True)["visible"] is True        # the Billing tab was opened
    o.form.lines._field("line_ids")                                                # and the Lines tab again for the table
    assert page.locator(".nav-link.active").inner_text() == "Lines"


def test_choose_by_label_picks_a_radio_of_the_named_group(page, tmp_path):
    from oqa.ui.controls import Controls
    group = '<div><label>{0}</label><ul>{1}</ul></div>'
    radio = '<li><label for="{0}{1}"><span>{1}</span></label><input type="radio" id="{0}{1}" name="{0}"></li>'
    html = "".join(group.format(name, "".join(radio.format(name, v) for v in ("Do", "Xanh"))) for name in ("Mau", "Vien"))
    page.set_content("<body></body>")
    page.evaluate("html => setTimeout(() => document.body.innerHTML = html, 400)", html)                 # the content comes after the dialog
    Controls(odoo(page, tmp_path, None)).label_choose("Vien", "Xanh")
    assert page.locator("input:checked").evaluate_all("els => els.map(e => e.id)") == ["VienXanh"]


def test_values_stay_on_their_line_when_tab_in_the_last_column_opens_the_next_one(page, tmp_path):
    page.set_content("""<body><div class="o_form_view"><div class="o_field_widget o_field_x2many_list" name="order_line"><div class="o_list_view">
      <table class="o_list_table"><tbody></tbody></table></div></div></div><script>
      const body = document.querySelector('tbody');
      const cell = name => '<td class="o_data_cell" name="' + name + '"><div class="o_field_widget o_field_float" name="' + name + '"><input value="0"></div></td>';
      function select(row) { document.querySelectorAll('tr').forEach(r => r.classList.toggle('o_selected_row', r === row)); }
      function add(id) {
        body.insertAdjacentHTML('beforeend', '<tr class="o_data_row" data-id="' + id + '">' + cell('product_uom_qty') + cell('discount') + '</tr>');
        const row = body.lastElementChild; select(row); row.addEventListener('mousedown', () => select(row));
        row.querySelector('[name=discount] input').addEventListener('keydown', e => { if (e.key === 'Tab' && !row.nextElementSibling) add('datapoint_next'); });
      }
      add('datapoint_1');</script></body>""")
    o = odoo(page, tmp_path, None)
    o.form.lines._fill("order_line", page.locator(".o_selected_row:visible"), {"discount": 10, "product_uom_qty": 3}, None, new=True)
    values = page.locator("tr").evaluate_all("rows => rows.map(r => [...r.querySelectorAll('input')].map(i => i.value))")
    assert values == [["3", "10"], ["0", "0"]]


def test_a_custom_screen_takes_any_playwright_code_and_its_check_fails_on_a_wrong_value(page, tmp_path):
    from oqa.ui.errors import ExpectFailed, ToolError
    from oqa.ui.screen_map import screen_map
    page.set_content('<div class="card"><h5>Median</h5><b>0.4</b></div><a href="#" onclick="document.title=\'cleared\'">Clear</a>')
    o = odoo(page, tmp_path, None)
    o.script.playwright("page.get_by_text('Clear').click()", "clear the filters")
    assert page.title() == "cleared"
    o.script.expect_playwright("expect(page.locator('b')).to_have_text('0.4')", "median is 0.4", highlight=".card")
    for code in ("expect(page.locator('b')).to_have_text('9', timeout=200)", "page.locator('b').inner_text() == '9'", "assert False"):
        with pytest.raises(ExpectFailed):
            o.script.expect_playwright(code, "median is nine")
    with pytest.raises(ToolError):
        o.script.playwright("page.no_such_call()", "a mistake in the code")
    found = {item.get("text"): item for item in screen_map(page)}
    assert found["Clear"]["clickable"] and page.locator(found["0.4"]["css"]).inner_text() == "0.4"
