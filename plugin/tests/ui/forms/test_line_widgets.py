import itertools
from unittest.mock import MagicMock, call

import pytest

from oqa.ui.errors import ExpectFailed, ToolError
from oqa.ui.expect import Expects
from oqa.ui.js import ROW_CELLS
from oqa.ui.lines import ADD, CARD_FORM, CARDS, ROWS
from oqa.ui.widgets import Form


def test_add_line_scopes_form_fields_and_restores_scope_on_error():
    o = MagicMock()
    form = Form(o)
    table, add_row = MagicMock(), MagicMock()
    o.visible.side_effect = lambda selector, root, **kwargs: [add_row] if selector == ADD else [table]
    form.set = MagicMock()
    edit_row = table.locator.return_value.first

    def fill(**values):
        assert form.row is edit_row
        assert values == {"product_template_id": "Laptop"}                       # one field at a time, each checked to be on this row
        raise ToolError("invalid line")

    form.set.side_effect = fill
    with pytest.raises(ToolError, match="invalid line"):
        form.lines.add("order_line", product_template_id="Laptop", product_uom_qty=2)
    add_row.click.assert_called_once()
    edit_row.wait_for.assert_called_once_with(state="visible", timeout=3000)
    assert form.row is None


def test_kanban_x2many_add_uses_the_visible_new_card_control():
    o = MagicMock()
    form = Form(o)
    widget, button = MagicMock(), MagicMock()
    widget.locator.side_effect = lambda selector: MagicMock(count=lambda: 1) if ".o_kanban_view" in selector else MagicMock(count=lambda: 0)
    widget.get_attribute.return_value = "o_field_widget o_field_x2many_kanban"
    button.get_attribute.return_value = "o-kanban-button-new"
    button.inner_text.return_value = "New"
    modal, save = MagicMock(), MagicMock()
    o.visible.side_effect = [[button], [modal], [], [modal], [save]]
    o.model = "parent.model"
    o.rpc.fields.return_value = {"child_ids": {"relation": "child.model"}}
    def set_values(**_values):
        assert o.model == "child.model"
    form.set = MagicMock(side_effect=set_values)
    form.lines._field = MagicMock(return_value=widget)

    form.lines.add("child_ids", name="Contact A", email="a@example.invalid")

    assert o._click_target.call_args_list == [call(button), call(save)]
    form.set.assert_called_once_with(name="Contact A", email="a@example.invalid")
    assert o.model == "parent.model"


def test_kanban_many2many_add_presses_new_in_the_select_dialog_then_saves_the_form():
    o = MagicMock()
    form = Form(o)
    widget, button = MagicMock(), MagicMock()
    widget.locator.side_effect = lambda selector: MagicMock(count=lambda: 1) if ".o_kanban_view" in selector else MagicMock(count=lambda: 0)
    widget.get_attribute.return_value = "o_field_widget o_field_many2many"
    button.get_attribute.return_value = "o-kanban-button-new"
    button.inner_text.return_value = "Add a line"
    select, new, form_dialog, save = (MagicMock() for _ in range(4))
    o.visible.side_effect = [[button], [select], [new], [form_dialog], [save]]
    o.model = "parent.model"
    o.rpc.fields.return_value = {"member_ids": {"relation": "res.users"}}

    def set_values(**_values):
        assert o.model == "res.users"
        assert form.row is form_dialog

    form.set = MagicMock(side_effect=set_values)
    form.lines._field = MagicMock(return_value=widget)

    form.lines._replace_tags = MagicMock()
    form.lines.add("member_ids", name="Ada", replace_tags={"tag_ids": ["Tag A"]})

    assert o._click_target.call_args_list == [call(button), call(new), call(save)]
    form.set.assert_called_once_with(name="Ada")
    form.lines._replace_tags.assert_called_once_with("tag_ids", ["Tag A"])
    assert o.model == "parent.model"
    assert form.row is None
    form_dialog.element_handle.return_value.wait_for_element_state.assert_called_once_with("hidden", timeout=5000)


def test_kanban_many2many_add_without_values_explains_what_is_missing():
    o = MagicMock()
    form = Form(o)
    widget, button, select, new = (MagicMock() for _ in range(4))
    widget.locator.side_effect = lambda selector: MagicMock(count=lambda: 1) if ".o_kanban_view" in selector else MagicMock(count=lambda: 0)
    widget.get_attribute.return_value = "o_field_widget o_field_many2many"
    button.get_attribute.return_value = "o-kanban-button-new"
    button.inner_text.return_value = "Add a line"
    o.visible.side_effect = [[button], [select], [new]]
    o.model = "parent.model"
    o.rpc.fields.return_value = {"member_ids": {"relation": "res.users"}}
    form.lines._field = MagicMock(return_value=widget)
    with pytest.raises(ToolError, match="pass its field values"):
        form.lines.add("member_ids")


def test_kanban_cards_ignore_the_add_card_and_spacing_ghosts():
    form = Form(MagicMock())
    widget, card = MagicMock(), MagicMock()
    widget.get_attribute.return_value = "o_field_widget o_field_one2many"
    widget.locator.side_effect = lambda selector: (MagicMock(count=lambda: 1) if ".o_kanban_view" in selector
                                                   else MagicMock(all=lambda: [card]))
    card.inner_text.return_value = "Contact A a@example.invalid"
    form.lines._field = MagicMock(return_value=widget)
    assert form.lines.cards("child_ids") == ["Contact A a@example.invalid"]
    selector = widget.locator.call_args.args[0]
    assert ":not(.o-kanban-button-new)" in selector and ":not(.o_kanban_ghost)" in selector


def test_kanban_cards_are_not_editable_in_place():
    form = Form(MagicMock())
    widget = MagicMock()
    widget.locator.side_effect = lambda selector: MagicMock(count=lambda: 1) if ".o_kanban_view" in selector else MagicMock(count=lambda: 0)
    widget.get_attribute.return_value = "o_field_widget o_field_one2many"
    form.lines._field = MagicMock(return_value=widget)
    with pytest.raises(ToolError, match="open a card on the live page"):
        form.lines.set("child_ids", name="Contact A")


def test_expect_line_reports_plain_kanban_text_as_an_unsupported_field():
    o, card = MagicMock(), MagicMock()
    widget = o.form.lines._field.return_value
    o.form.lines._kind.return_value = "kanban"
    widget.locator.return_value.count.return_value = 1
    widget.locator.return_value.nth.return_value = card
    card.locator.return_value.count.return_value = 0
    with pytest.raises(ToolError, match="does not render 'name' as a named field"):
        Expects.expect_line(o, "child_ids", name="Example")


def test_kanban_x2many_exposes_card_text_and_count():
    form = Form(MagicMock())
    widget, card = MagicMock(), MagicMock()
    widget.get_attribute.return_value = "o_field_widget o_field_x2many_kanban"
    widget.locator.side_effect = lambda selector: (MagicMock(count=lambda: 1) if ".o_kanban_view" in selector
                                                     else MagicMock(all=lambda: [card]))
    card.inner_text.return_value = "Contact A a@example.invalid"
    form.lines._field = MagicMock(return_value=widget)
    assert form.lines.cards("child_ids") == ["Contact A a@example.invalid"]
    form.lines._field = MagicMock(return_value=widget)
    assert form.lines.count("child_ids") == 1


def test_x2many_reads_row_text_instead_of_only_descendant_tags():
    widget = MagicMock()
    widget.get_attribute.return_value = "o_field_widget o_field_sol_o2m o_field_one2many"
    table, rows = MagicMock(), MagicMock()
    table.count.return_value = 1
    rows.evaluate_all.return_value = [["Laptop", "2", "15%"]]
    widget.locator.side_effect = {".o_list_view.o_field_x2many:visible": table, ROWS: rows}.__getitem__
    assert Form(MagicMock()).read("order_line", widget) == "Laptop 2 15%"
    rows.evaluate_all.assert_called_once_with(ROW_CELLS)


def test_x2many_reads_visible_kanban_card_text():
    widget, empty_list, cards, card = (MagicMock() for _ in range(4))
    widget.get_attribute.return_value = "o_field_widget o_field_x2many_kanban"
    empty_list.count.return_value = 0
    cards.count.return_value = 2
    cards.all.return_value = [card, card]
    card.inner_text.return_value = "Contact A a@example.invalid"
    widget.locator.side_effect = {".o_list_view.o_field_x2many:visible": empty_list,
                                  ".o_kanban_view.o_field_x2many:visible": cards,
                                  CARDS: cards}.__getitem__
    assert Form(MagicMock()).read("child_ids", widget) == "Contact A a@example.invalid\nContact A a@example.invalid"


def test_add_line_replaces_default_tags_after_setting_other_fields():
    o = MagicMock()
    form = Form(o)
    form.set = MagicMock()
    table, add_row, tax_widget = MagicMock(), MagicMock(), MagicMock()
    o.visible.side_effect = lambda selector, root, **kwargs: [add_row] if selector == ADD else [table]
    form.widget = MagicMock(return_value=tax_widget)
    tags = tax_widget.locator.return_value
    tags.count.side_effect = [2, 0]
    remove = tags.locator.return_value
    remove.count.return_value = 1

    form.lines.add("invoice_line_ids", product_id="Consulting", replace_tags={"tax_ids": ["10%"]})

    assert remove.first.click.call_count == 2
    assert [call.kwargs for call in form.set.call_args_list] == [
        {"product_id": "Consulting"}, {"tax_ids": ["10%"]},
    ]


def test_edit_line_activates_the_named_cell_of_the_selected_row():
    o = MagicMock()
    form = Form(o)
    form.lines._show_optional = MagicMock()
    form.set = MagicMock()
    table, rows, selected, clicked = (MagicMock() for _ in range(4))
    o.visible.return_value = [table]
    table.locator.side_effect = {ROWS: rows, ".o_selected_row:visible": selected,
                                 ".o_kanban_view:visible": MagicMock(count=lambda: 0),
                                 ".o_list_view:visible": MagicMock(count=lambda: 1)}.__getitem__
    rows.count.return_value = 2
    target = rows.nth.return_value
    target.and_.return_value.count.return_value = 0
    target.locator.return_value = clicked
    clicked.count.return_value = 1

    form.lines.set("line_ids", row=1, quantity=3)
    rows.nth.assert_called_once_with(1)
    target.locator.assert_called_once_with("td[name='quantity']:visible")
    o._click_target.assert_called_once_with(clicked)
    form.set.assert_called_once_with(quantity=3)
    assert form.row is None


def test_hidden_line_column_is_enabled_by_technical_checkbox_name():
    o, table, toggle, checkbox, header = (MagicMock() for _ in range(5))
    header.count.return_value = 0
    toggle.count.return_value = 1
    checkbox.is_checked.return_value = False
    table.locator.side_effect = {
        "th[data-name='discount']:visible": header,
        ".o_optional_columns_dropdown button:visible": toggle,
    }.__getitem__
    o.visible.return_value = [checkbox]
    Form(o).lines._show_optional(table, {"discount"})
    assert "input[name='discount']" in o.visible.call_args.args[0]
    assert [call.args[0] for call in o._click_target.call_args_list] == [toggle, checkbox]


def test_statusbar_value_is_the_current_status():
    widget = MagicMock()
    widget.get_attribute.return_value = "o_field_widget o_field_statusbar"
    current, table = MagicMock(), MagicMock()
    table.count.return_value = 0
    current.count.return_value = 1
    current.first.inner_text.return_value = "Draft"
    widget.locator.side_effect = {".o_list_view.o_field_x2many:visible": table,
                                  ".o_kanban_view.o_field_x2many:visible": table,
                                  ".o_arrow_button_current:visible, [aria-current=step]:visible": current}.__getitem__
    assert Form(MagicMock()).read("state", widget) == "Draft"


def test_many2many_returns_selected_tags_even_with_a_search_input():
    widget = MagicMock()
    widget.get_attribute.return_value = "o_field_widget o_field_many2many_tax_tags"
    empty, tags, search = MagicMock(), MagicMock(), MagicMock()
    empty.count.return_value = 0
    tags.count.return_value = 2
    tags.all_inner_texts.return_value = ["15%", "10%"]
    search.first.input_value.return_value = ""
    widget.locator.side_effect = {
        ".o_list_view.o_field_x2many:visible": empty,
        ".o_kanban_view.o_field_x2many:visible": empty,
        "input[type=checkbox]": empty, "select": empty,
        ".o_tag, .badge": tags, "input[type=radio]:checked": empty, "input:not([type=hidden]), textarea": search,
    }.__getitem__
    assert Form(MagicMock()).read("tax_ids", widget) == "15%, 10%"


def test_many2one_does_not_choose_the_first_of_duplicate_exact_labels():
    o, widget = MagicMock(), MagicMock()
    o.page.locator.return_value.evaluate_all.return_value = [["ACME", ""], ["ACME", ""]]
    with pytest.raises(ToolError, match="2 options have the same label"):
        Form(o)._pick(widget, "partner_id", "ACME")
    o.page.locator.return_value.filter.assert_not_called()


def test_many2one_reports_an_unset_dependency_without_querying_an_unresolved_domain():
    o = MagicMock()
    o._form_meta.return_value = {"fields": [
        {"name": "department_id"},
        {"name": "job_id", "relation": "hr.job", "domain": "[('department_id', '=', department_id)]"},
    ]}
    form = Form(o)
    form.values = MagicMock(return_value={"department_id": False})
    candidates, reason = form._lookup_first("job_id")
    assert candidates == [] and "fields referenced by the live domain: department_id" in reason
    form.values.return_value = {"department_id": "Engineering"}
    candidates, reason = form._lookup_first("job_id")
    assert candidates == [] and "current form and context" in reason
    o.rpc.search_read.assert_not_called()


def test_many2one_distinguishes_no_records_from_a_typing_hint():
    from oqa.ui.errors import FixtureNeeded

    o = MagicMock()
    o.setup_allowed, o.under_test = {("hr.job", "create")}, set()
    o._form_meta.return_value = None
    o.rpc.fields.return_value = {"job_id": {"relation": "hr.job", "domain": []}}
    o.rpc.search_read.side_effect = [[], [{"display_name": "Sales Manager"}]]
    form = Form(o)
    with pytest.raises(FixtureNeeded, match="data.create") as err:
        form._lookup_first("job_id")
    assert err.value.diagnosis["field"] == "job_id"
    assert form._lookup_first("job_id") == (["Sales Manager"], "")


def test_radio_selection_error_lists_the_visible_labels():
    o, widget, empty, options = (MagicMock() for _ in range(4))
    person, company = MagicMock(), MagicMock()
    person.inner_text.return_value = "Person"
    company.inner_text.return_value = "Company"
    empty.count.return_value = 0
    options.all.return_value = [person, company]
    widget.locator.side_effect = lambda sel: options if ".o_selection_badge" in sel else empty
    form = Form(o)
    with pytest.raises(ToolError, match="Options: .*Person.*Company"):
        form._select(widget, "company_type", "Individual")
    form._select(widget, "company_type", "Person")
    o._click_target.assert_called_once_with(person)


def test_radio_field_reads_the_checked_labels_text():
    widget, empty, checked = (MagicMock() for _ in range(3))
    widget.get_attribute.return_value = "o_field_radio"
    empty.count.return_value = 0
    checked.count.return_value = 1
    checked.first.locator.return_value.inner_text.return_value = "Company"
    widget.locator.side_effect = lambda sel: checked if sel == "input[type=radio]:checked" else empty
    assert Form(MagicMock()).read("company_type", widget) == "Company"


def test_many2one_can_match_the_rendered_company_and_contact_across_a_separator():
    o, widget = MagicMock(), MagicMock()
    o.page.locator.return_value.evaluate_all.return_value = [["Company B Alex", ""], ["Company A Alex", ""]]
    form = Form(o)
    form._confirm_choice = MagicMock()
    form._pick(widget, "partner_id", "Company B, Alex")
    form._confirm_choice.assert_called_once_with("partner_id", "Company B Alex", widget)
    assert o.page.locator.return_value.filter.call_args.kwargs["has_text"].match("Company B  Alex")


def test_save_reports_when_form_stays_dirty_without_a_validation_message(monkeypatch):
    o = MagicMock()
    o.scope.return_value = o.page                           # a form on the page, not in a dialog: Save is judged by the page
    o.visible.return_value = [MagicMock()]
    o.page.url = "http://odoo/new"
    o.page.evaluate.return_value = {"n": [], "d": [], "inv": [], "formSaveVisible": False}
    clock = itertools.chain([0, 1], itertools.repeat(5))                  # other threads read the same clock
    monkeypatch.setattr("oqa.ui.widgets.time.time", lambda: next(clock))
    with pytest.raises(ToolError, match="Save neither succeeded nor showed a message"):
        Form(o).save()


def test_date_activates_the_odoo_19_date_button_before_editing():
    o, widget = MagicMock(spec=["page", "_click_target", "visible"]), MagicMock()
    inp, button = MagicMock(), MagicMock()
    widget.locator.side_effect = {"input:visible": inp, "button[data-field]:visible": button}.__getitem__
    inp.first.count.return_value = 0
    Form(o)._date(widget, "12/18/2026", "date")
    button.first.focus.assert_called_once_with(timeout=3000)
    inp.first.fill.assert_called_once_with("12/18/2026", timeout=3000)


def test_setting_an_existing_localized_date_does_not_reopen_the_date_picker():
    from datetime import date

    o = MagicMock()
    o.data.format_date.return_value = "12/04/2026"
    form = Form(o)
    form.widget = MagicMock()
    form.read = MagicMock(return_value="12/04/2026")
    form._set_one("date", date(2026, 12, 4))
    form.widget.assert_called_once_with("date", for_read=True)


def test_read_date_uses_the_full_value_from_the_odoo_tooltip():
    widget = MagicMock()
    widget.get_attribute.return_value = "o_field_date"
    empty, tooltip = MagicMock(), MagicMock()
    empty.count.return_value = 0
    tooltip.first.get_attribute.return_value = "12/18/2026"
    widget.locator.side_effect = {
        ".o_list_view.o_field_x2many:visible": empty, ".o_kanban_view.o_field_x2many:visible": empty,
        "input[type=checkbox]": empty,
        "select": empty, ".o_tag, .badge": empty, "input:not([type=hidden]), textarea": empty,
        "input[type=radio]:checked": empty, "[data-tooltip]:visible": tooltip,
    }.__getitem__
    assert Form(MagicMock()).read("validity_date", widget) == "12/18/2026"


def test_expect_line_checks_the_named_cell_and_profile_numeric_format():
    from oqa.ui.data import Data

    o = Expects()
    o.model = None
    o.form, o.rpc, o.shot, o._check = (MagicMock() for _ in range(4))
    o.rpc.user_context = {"lang": "fr_FR"}
    o.rpc.search_read.return_value = [{"decimal_point": ",", "thousands_sep": " "}]
    Data(o)
    table = o.form.lines._field.return_value
    rows = table.locator.return_value
    rows.count.return_value = 1
    cell = rows.nth.return_value.locator.return_value
    cell.count.return_value = 1
    cell.evaluate.return_value = "2,00 €"

    assert o.expect_line("line_ids", quantity=2) == {"quantity": "2,00 €"}
    rows.nth.return_value.locator.assert_called_with("td[name='quantity']:visible")
    with pytest.raises(ExpectFailed, match="line_ids.quantity"):
        o.expect_line("line_ids", quantity=200)


def test_stat_widget_reads_its_value_without_the_caption():
    widget = MagicMock()
    widget.get_attribute.return_value = "o_field_widget o_field_statinfo"
    widget.inner_text.return_value = "1 Sale Orders"
    value = widget.locator.return_value
    value.count.return_value = 1
    value.first.inner_text.return_value = "1"
    assert Form(MagicMock()).read("sale_order_count", widget) == "1"
    widget.locator.assert_called_once_with(".o_stat_value:visible")


def test_expect_visible_checks_records_without_a_form_field():
    o = Expects()
    o.scope, o.page, o.visible, o._check, o.diagnose = MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock(return_value={})
    o.visible.side_effect = [[], [MagicMock()], [MagicMock()]]
    with pytest.raises(ToolError, match="form widget on a records view"):
        o.expect_visible(field="name")
    o.expect_visible(view="records")
    assert o._check.call_args.args[:2] == ("visible", "'records' visible ✓")
def test_expect_visible_finds_a_view_behind_a_dialog():
    o = Expects()
    o.scope, o.page, o.visible, o._check, o._button_selector = MagicMock(), MagicMock(), MagicMock(return_value=[MagicMock()]), MagicMock(), MagicMock(return_value="button")
    o.expect_visible(view="form")
    assert o.visible.call_args.args[1] is o.page
    o.expect_visible(button="Save")
    assert o.visible.call_args.args[1] is o.scope.return_value


def test_missing_dialog_field_does_not_use_the_parent_form_metadata():
    o = MagicMock()
    dialog = o.scope.return_value
    o.visible.return_value = []

    with pytest.raises(ToolError, match="payment_difference_handling.*active dialog"):
        Form(o).widget("payment_difference_handling")

    o.visible.assert_called_once_with(".o_field_widget[name='payment_difference_handling']", dialog)
    o._form_meta.assert_not_called()
    o.rpc.fields.assert_not_called()


def test_save_refusal_names_invalid_fields_alongside_odoo_notification():
    o = MagicMock()
    o.scope.return_value = o.page
    o.visible.side_effect = [[MagicMock()], [MagicMock()]]
    o.page.evaluate.return_value = {
        "n": ["Missing required fields", "", ""],
        "d": [],
        "inv": ["resource_id", None, "date_from", "resource_id"],
        "formSaveVisible": False,
    }
    with pytest.raises(ToolError) as refused:
        Form(o).save()

    assert str(refused.value) == "Save was refused by Odoo: Invalid fields: resource_id, date_from | Missing required fields"


def test_line_fill_reapplies_numeric_column_overwritten_by_async_onchange():
    o = MagicMock()
    form = Form(o)
    form.lines._show_optional = MagicMock()
    form.set = MagicMock()
    form.read = MagicMock(side_effect=lambda name: {"quantity": "1.00", "price_unit": "1.00"}[name])
    row = MagicMock()

    form.lines._fill("invoice_line_ids", row, {"product_id": "Service A", "quantity": 1, "price_unit": 70}, None, new=True)

    assert [call.kwargs for call in form.set.call_args_list] == [
        {"product_id": "Service A"}, {"quantity": 1}, {"price_unit": 70},
        {"price_unit": 70},
    ]


def test_list_add_that_opens_a_dialog_fills_the_dialog_and_saves():
    """A list x2many without inline editing opens a record dialog on Add: write the values there and press Save & close."""
    o = MagicMock()
    form = Form(o)
    table, add_link, dialog, save = MagicMock(), MagicMock(), MagicMock(), MagicMock()
    table.locator.return_value.count.return_value = 0               # no .o_selected_row after the click
    dialog.evaluate.return_value = True                             # the dialog does not contain the table
    save.inner_text.return_value = "保存して閉じる"

    def visible(selector, root, **kwargs):
        if selector == ADD:
            return [add_link]
        if selector == CARD_FORM:
            return [dialog]
        if selector == ".o_form_button_save":
            return []
        return [save]                                                # the dialog's buttons
    o.visible.side_effect = visible
    o.model = "parent.model"
    o.rpc.fields.return_value = {"incident_task_ids": {"relation": "task.model"}}
    form.lines._field = MagicMock(return_value=table)
    form.lines._kind = MagicMock(return_value="list")
    form.lines._show_optional = MagicMock()
    seen = {}
    form.set = MagicMock(side_effect=lambda **v: seen.update(model=o.model, values=v))

    form.lines.add("incident_task_ids", subject="S1")

    assert seen == {"model": "task.model", "values": {"subject": "S1"}}
    assert o._click_target.call_args_list == [call(save)]
    assert o.model == "parent.model"


def test_link_many_searches_once_by_the_shared_prefix_when_the_picker_page_lacks_the_records():
    o = MagicMock()
    form = Form(o)
    dialog = MagicMock()
    row_a, row_b = MagicMock(), MagicMock()
    texts = ["AUTO_TEST_case-c1_X", "AUTO_TEST_case-c2_X"]
    form.lines._positioned_item = MagicMock(side_effect=[(0, row_a), (1, row_b)])

    form.lines._link_by_search(dialog, texts)

    o.list._search.assert_called_once_with(dialog, "", "AUTO_TEST_case-c", by_default=True)
    assert o.list._select.call_count == 2
    o.dialog._confirm_records.assert_called_once_with(dialog)


def test_link_many_without_a_shared_search_text_asks_for_search_value():
    o = MagicMock()
    with pytest.raises(ToolError, match="share no search text"):
        Form(o).lines._link_by_search(MagicMock(), ["Alpha", "Zulu"])


def test_expect_text_in_dialog_accepts_an_odoo_notification_and_says_so():
    from oqa.ui.session import Odoo
    o = MagicMock()
    modal, toast, hit = MagicMock(), MagicMock(), MagicMock()
    modal.get_by_text.return_value.count.return_value = 0
    toast.get_by_text.return_value.count.return_value = 1
    toast.get_by_text.return_value.nth.return_value = hit
    hit.is_visible.return_value = True
    o.page.locator.side_effect = lambda sel: MagicMock(last=modal) if sel == ".modal .modal-content" else toast
    Odoo.expect_text(o, "ステータス", within="dialog")
    assert "in a notification, not a dialog" in o._check.call_args.args[1]
