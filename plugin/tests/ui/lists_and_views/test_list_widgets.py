from unittest.mock import MagicMock, call

import pytest

from oqa.ui.errors import ExpectFailed, ToolError
from oqa.ui.controls import Controls
from oqa.ui.downloads import capture_download
from oqa.ui.expect import Expects
from oqa.ui.js import IMPORT_PREVIEW, IMPORT_READY, RECORDS, RECORD_VIEWS, TOP_LEVEL
from oqa.ui.listview import ListView
from oqa.ui.session import Odoo
from oqa.ui.widgets import Form


def test_labeled_input_resolves_an_unassociated_label_and_blurs_after_fill():
    o, caption, wrapper, textbox = (MagicMock() for _ in range(4))
    o.scope.return_value = o.page
    o.page.get_by_label.return_value.and_.return_value.all.return_value = []
    o.page.locator.return_value.filter.return_value.all.return_value = [caption]
    caption.locator.return_value = wrapper
    wrapper.and_.return_value.all.return_value = []
    wrapper.locator.return_value.all.return_value = [textbox]
    textbox.evaluate.return_value = "INPUT"

    Controls(o).label_fill("Order Reference", "Example")

    o.page.get_by_label.assert_called_with("Order Reference", exact=True)
    textbox.fill.assert_called_once_with("Example", timeout=3000)
    textbox.blur.assert_called_once_with(timeout=3000)


def test_click_download_is_saved_in_the_case_output_and_can_be_checked(tmp_path):
    o, button = MagicMock(), MagicMock()
    o.evidence_dir = tmp_path / "evidence"
    event = o.page.expect_download.return_value.__enter__.return_value
    event.value.suggested_filename = "../Report.XLSX"
    event.value.save_as.side_effect = lambda path: path.write_bytes(b"Example")

    download = capture_download(o, button, "Download report")

    assert download.path.is_relative_to(tmp_path / "downloads")
    assert download.path.read_bytes() == b"Example"
    assert download.filename == "../Report.XLSX"
    o._click_target.assert_called_once_with(button)
    checks = Expects()
    checks._check = MagicMock()
    assert checks.expect_download(download, suffix=".xlsx") == download.path
    with pytest.raises(ExpectFailed):
        checks.expect_download(download, suffix=".pdf")


def test_ready_filter_enabled_does_not_toggle_an_active_filter():
    o, toggle, section, item = (MagicMock() for _ in range(4))
    toggle.get_attribute.return_value = "true"
    toggle.count.return_value = 1
    item.get_attribute.side_effect = {"aria-checked": "true"}.get
    item.inner_text.return_value = "Draft"
    o.visible.side_effect = [[MagicMock()], [toggle], [section], [item]]

    ListView(o).filter("Draft", enabled=True)

    o._click_target.assert_called_once_with(toggle)


def test_sort_clicks_until_the_visible_direction_matches():
    o, header = MagicMock(), MagicMock()
    o.visible.return_value = [header]
    header.get_attribute.side_effect = lambda name: {
        "data-name": "name", "class": "o_column_sortable", "aria-sort": None,
    }[name]
    header.locator.return_value.count.side_effect = [0, 0, 1, 0, 1]
    ListView(o).sort("name", "descending")
    assert o._click_target.call_args_list == [call(header), call(header)]


def test_optional_column_toggle_rechecks_the_visible_list_header():
    o, toggle, box = MagicMock(), MagicMock(), MagicMock()
    toggle.get_attribute.side_effect = ["false", "true"]
    box.get_attribute.return_value = "file_format"
    o.visible.side_effect = [[toggle], [box]]
    view = ListView(o)
    view.columns = MagicMock(side_effect=[["name", "file_format"], ["name"]])

    view.set_column("file_format", visible=False)

    box.set_checked.assert_called_once_with(False, timeout=3000)
    assert o._click_target.call_args_list == [call(toggle), call(toggle)]


def test_custom_rule_uses_the_field_picker_and_native_operator_value():
    o = MagicMock()
    menu, dialog, rule, picker, field, operator, editor, apply = (MagicMock() for _ in range(8))
    o.visible.side_effect = [[MagicMock()], [MagicMock()], [menu], [dialog], [rule], [picker],
                             [field], [operator], [editor], [apply]]
    operator.locator.return_value.evaluate_all.return_value = ['"ilike"']
    dialog.is_visible.return_value = False

    ListView(o).where("name", "ilike", "Report")

    operator.select_option.assert_called_once_with(value='"ilike"', timeout=3000)
    editor.fill.assert_called_once_with("Report", timeout=3000)
    assert o._click_target.call_args_list[-4:] == [call(menu), call(picker), call(field), call(apply)]


def test_custom_rules_switch_connector_and_edit_the_new_condition():
    o, menu, dialog, first, connector, add, second, apply = (MagicMock() for _ in range(8))
    o.visible.side_effect = [[MagicMock()], [MagicMock()], [menu], [dialog], [first], [connector], [add],
                             [first, second], [apply]]
    connector.inner_text.side_effect = ["any", "all"]
    dialog.is_visible.return_value = False
    view = ListView(o)
    view._edit_rule = MagicMock()

    view.where_rules([("name", "ilike", "Alpha"), ("name", "ilike", "Beta")])

    assert view._edit_rule.call_args_list == [
        call(first, "name", "ilike", "Alpha"), call(second, "name", "ilike", "Beta"),
    ]
    assert o._click_target.call_args_list[-4:] == [call(menu), call(connector), call(add), call(apply)]


def test_custom_group_uses_the_select_when_properties_shares_its_class():
    o, toggle, properties, select = (MagicMock() for _ in range(4))
    view = ListView(o)
    view._ensure_list = MagicMock()
    view._open_search_menu = MagicMock(return_value=toggle)
    o.visible.side_effect = lambda selector, *_args, **_kwargs: (
        [select] if selector == "select.o_add_custom_group_menu" else [properties, select])
    select.locator.return_value.evaluate_all.return_value = ["country_id"]

    view.group_by("country_id")

    select.select_option.assert_called_once_with(value="country_id", timeout=3000)
    properties.select_option.assert_not_called()


def test_search_more_uses_only_the_active_field_widget():
    o, field, autocomplete, search_more = (MagicMock() for _ in range(4))
    form = Form(o)
    form._state_widgets = MagicMock(return_value=[field])
    o.visible.side_effect = [[autocomplete], [search_more]]
    autocomplete.get_attribute.return_value = "false"

    form.open_search_more("partner_id")

    assert all(request.args[1] is field for request in o.visible.call_args_list)
    assert o._click_target.call_args_list == [call(autocomplete), call(search_more)]
    o.dialog._record_list.assert_called_once()


def test_field_state_exposes_conflicting_widget_modifiers_in_the_active_form():
    o, readonly, editable = MagicMock(), MagicMock(), MagicMock()
    o.scope.return_value = o.page.locator(".modal-content")
    o.visible.side_effect = [[MagicMock()], [readonly, editable]]
    readonly.get_attribute.side_effect = {"name": "name", "class": "o_readonly_modifier"}.get
    editable.get_attribute.side_effect = {"name": "name", "class": "o_required_modifier"}.get
    assert Form(o).field_state("name") == {"visible": True, "widgets": [
        {"readonly": True, "required": False}, {"readonly": False, "required": True},
    ]}
    assert all(request.args[1] is o.scope.return_value for request in o.visible.call_args_list)


def test_control_state_distinguishes_disabled_and_absent_controls():
    o, button = MagicMock(), MagicMock()
    o.visible.return_value = [button]
    button.inner_text.return_value = "Generate"
    button.get_attribute.side_effect = {"aria-disabled": "true"}.get
    assert Controls(o).state("Generate") == {"visible": True, "enabled": False}
    assert Controls(o).state("Publish") == {"visible": False, "enabled": None}


def test_search_label_comes_from_the_active_actions_search_view():
    o = MagicMock()
    o.action_xmlid = "sale.products"
    o.screens = {"sale.products": {"views": {"search": {"fields": [{"name": "name", "label": "Product"}]}}}}
    o.rpc.fields.return_value = {"name": {"string": "Name"}}

    assert ListView(o)._label("name") == "Product"
    o.rpc.fields.assert_not_called()


def test_search_can_select_a_visible_label_from_a_button_action():
    o, option = MagicMock(), MagicMock()
    option.inner_text.return_value = "Search Product for: AX-25"
    o.visible.side_effect = [[MagicMock()], [option]]
    ListView(o).search("name", "AX-25", label="Product")
    o._click_target.assert_called_once_with(option)
    o.rpc.fields.assert_not_called()


def test_expect_rows_checks_visible_kanban_records():
    expectations = Expects()
    card = MagicMock()
    card.inner_text.return_value = "Consulting"
    expectations.visible = MagicMock(return_value=[card])
    expectations.page = MagicMock()
    expectations.scope = MagicMock(return_value=expectations.page)
    expectations._check = MagicMock()

    assert expectations.expect_rows(contains=["Consulting"]) == ["Consulting"]
    assert expectations.visible.call_args.args[0] == RECORDS
    assert expectations._check.call_args.args[2] == [card]


def test_actions_menu_confirms_the_selected_item_when_requested():
    o = MagicMock()
    toggle, item, dialog, button = (MagicMock() for _ in range(4))
    item.inner_text.return_value = "Archive"
    o.visible.side_effect = [[toggle], [item], [dialog], [button]]
    o._open_actions.side_effect = lambda: Odoo._open_actions(o)
    o._actions_toggle.side_effect = lambda: Odoo._actions_toggle(o)
    o._answer_dialog.side_effect = lambda confirm, required: Odoo._answer_dialog(o, confirm, required=required)

    Odoo.action_menu(o, "Archive", confirm=True)
    item.click.assert_called_once()
    assert o.visible.call_args.args[1] is dialog
    o._click_target.assert_called_once_with(button)


def test_actions_menu_prefers_gear_when_print_shares_the_toolbar():
    o, actions, printing = MagicMock(), MagicMock(), MagicMock()
    o.visible.side_effect = lambda selector, *args, **kwargs: (
        [actions] if ".o_cp_action_menus:not(:has(button .fa-cog" in selector else [actions, printing])
    o._actions_toggle.side_effect = lambda: Odoo._actions_toggle(o)
    Odoo._open_actions(o)
    actions.click.assert_called_once()
    printing.click.assert_not_called()


def test_actions_gear_of_the_screen_wins_over_the_gear_of_an_embedded_view():
    o, own, embedded = MagicMock(), MagicMock(), MagicMock()
    own.evaluate.return_value, embedded.evaluate.return_value = True, False     # embedded: its control panel sits inside .o_content
    o.visible.return_value = [embedded, own]
    assert Odoo._actions_toggle(o) == [own]


def test_select_all_matching_expands_page_selection_and_confirms_total():
    o, button = MagicMock(), MagicMock()
    o.visible.return_value = [button]
    view = ListView(o)
    view._select = MagicMock()
    view.selection_count = MagicMock(return_value=204)
    view.page_range = MagicMock(return_value=(1, 80, 204))
    view.select_all(matching=True)
    view._select.assert_called_once()
    o._click_target.assert_called_once_with(button)
    view.page_range.assert_called_once_with(exact=True)


def test_field_lookup_in_dialog_never_reads_background_field():
    o = MagicMock()
    o.visible.side_effect = lambda selector, root, **kwargs: [MagicMock()] if root is o.page else []
    form = Form(o)
    form._why = MagicMock(return_value="")
    with pytest.raises(ToolError, match="not visible"):
        form.widget("name", for_read=True)
    assert o.visible.call_count == 1


def test_click_can_activate_a_notebook_tab_by_its_accessible_label():
    o, tab = MagicMock(), MagicMock()
    tab.inner_text.return_value = "Other Info"
    o.visible.return_value = [tab]
    Odoo.click(o, label="Other Info")
    assert "[role=tab]" in o.visible.call_args.args[0]
    o._click_target.assert_called_once_with(tab)


def test_import_file_opens_the_preview_through_the_control_panel_upload(tmp_path):
    o, menu = MagicMock(), MagicMock()
    fixture = tmp_path / "products.csv"
    fixture.write_text("Name\nSample\n", encoding="utf-8")
    menu.inner_text.return_value = "Import"
    o.visible.side_effect = [[], [MagicMock()], [], [], [menu]]
    ListView(o).import_file(fixture)
    o._open_actions.assert_called_once()
    o._click_target.assert_called_once_with(menu)
    assert "button.o_import_file" in o.page.locator.call_args.args[0]
    o.page.locator.return_value.first.set_input_files.assert_called_once_with(str(fixture), timeout=3000)
    assert o._wait_view.call_args_list == [call(IMPORT_READY), call(IMPORT_PREVIEW)]


def test_open_import_is_a_noop_on_the_upload_screen():
    o = MagicMock()
    o.visible.return_value = [MagicMock()]
    ListView(o).open_import()
    assert IMPORT_READY in o.visible.call_args.args[0]
    o._wait_view.assert_not_called()
    o._click_target.assert_not_called()


def test_record_count_uses_the_records_view_in_the_current_scope():
    o, view = MagicMock(), MagicMock()
    o.visible.side_effect = [[], [], [view]]
    assert Expects.expect_count(o, 0) == 0
    assert o.visible.call_args_list[1:] == [
        call(RECORDS, o.scope.return_value, timeout=0),
        call(RECORD_VIEWS, o.scope.return_value, timeout=0),
    ]


def test_pager_uses_the_current_control_panel_and_checks_exact_range():
    o, pager, button = MagicMock(), MagicMock(), MagicMock()
    o.visible.side_effect = [[pager], [button], [pager]]
    pager.locator.side_effect = {
        ".o_pager_value": MagicMock(inner_text=lambda **_: "81-81"),
        ".o_pager_limit": MagicMock(inner_text=lambda **_: "81"),
    }.__getitem__
    o.list = ListView(o)
    o.list.page("next")
    o._click_target.assert_called_once_with(button)
    assert ".o_control_panel .o_pager" in o.visible.call_args_list[0].args[0]
    assert Expects.expect_page(o, 81, 81, 81) == (81, 81, 81)


def test_pager_does_not_treat_a_lower_bound_as_the_total():
    o, pager = MagicMock(), MagicMock()
    o.visible.return_value = [pager]
    pager.locator.side_effect = {
        ".o_pager_value": MagicMock(inner_text=lambda **_: "1-80"),
        ".o_pager_limit": MagicMock(inner_text=lambda **_: "80+"),
    }.__getitem__
    with pytest.raises(ToolError, match="approximate total"):
        ListView(o).page_range()


def test_group_counts_and_expand_use_the_header_and_ignore_its_internal_pager():
    o, header = MagicMock(), MagicMock()
    o.visible.return_value = [header]
    header.locator.return_value.evaluate.return_value = "Japan (41)"
    header.get_attribute.return_value = "o_group_header"
    o.list = ListView(o)
    o.list.expand_group("Japan")
    header.locator.assert_called_with(".o_group_name")
    assert Expects.expect_groups(o, {"Japan": 41}) == [("Japan", 41)]
    with pytest.raises(ExpectFailed):
        Expects.expect_groups(o, {"Japan": 4})


def test_select_row_uses_the_record_selector_with_explicit_checked_state():
    o, row, box = MagicMock(), MagicMock(), MagicMock()
    o.visible.side_effect = [[row], [box]]
    row.inner_text.return_value = "Case contact"
    ListView(o).select_row("Case contact", selected=False)
    box.set_checked.assert_called_once_with(False, timeout=3000)
    assert o.visible.call_args.args[1] is row


def test_view_switch_uses_the_technical_type():
    o, button = MagicMock(), MagicMock()
    o.visible.side_effect = [[], [button]]
    ListView(o).switch("list")
    assert o.visible.call_args.args[0] == ".o_cp_switch_buttons button.o_list"
    o._click_target.assert_called_once_with(button)
    o._wait_view.assert_called_once_with(f".o_list_view{TOP_LEVEL}")


def test_open_row_prefers_the_cell_containing_the_record_without_an_embedded_control():
    o, row, cells = MagicMock(), MagicMock(), MagicMock()
    o.visible.return_value = [row]
    row.inner_text.return_value = "Consulting 80.00"
    row.get_attribute.return_value = "o_data_row"
    opener = MagicMock()
    opener.count.return_value = 0
    row.locator.side_effect = lambda selector: opener if "open_form_view" in selector else cells

    ListView(o).open_row("Consulting")
    assert ":not(:has(a, button, input" in row.locator.call_args.args[0]
    assert cells.filter.call_args.kwargs["has_text"].search("Consulting")
    o._click_target.assert_called_once_with(cells.filter.return_value.first)
    row.click.assert_not_called()


def test_click_target_moves_the_pointer_off_a_visible_odoo_tooltip():
    o, button = MagicMock(), MagicMock()
    tooltip = o.page.locator.return_value
    tooltip.count.return_value = 1
    Odoo._click_target(o, button)
    o.page.mouse.move.assert_called_once_with(0, 0)
    tooltip.first.wait_for.assert_called_once_with(state="hidden", timeout=1500)
    button.click.assert_called_once_with(timeout=3000)


def test_visible_filters_every_selector_in_a_group_before_loading_matches():
    o, root = MagicMock(), MagicMock()
    matches = root.locator.return_value
    assert Odoo.visible(o, ".list, .kanban", root, timeout=0) is matches.all.return_value
    root.locator.assert_called_once_with(":is(.list, .kanban):visible")
    matches.first.wait_for.assert_not_called()
    Odoo.visible(o, ".list, .kanban", root, timeout=1)
    matches.first.wait_for.assert_called_once_with(state="visible", timeout=1000)


def test_open_row_on_kanban_card_clicks_direct_open_link_even_when_can_open_is_zero():
    o, card, openers = MagicMock(), MagicMock(), MagicMock()
    o.current_view.return_value = "kanban"
    o.visible.return_value = [card]
    o.action_xmlid = "hr.hr_department_kanban_action"
    o.screens = {"hr.hr_department_kanban_action": {"views": {"kanban": {"attrs": {"can_open": "0"}}}}}
    card.inner_text.return_value = "QA Dept\n0 Employees"
    card.get_attribute.return_value = "o_kanban_record d-flex"
    openers.count.return_value = 1
    matched = MagicMock()
    matched.count.return_value = 1
    openers.filter.return_value = matched
    card.locator.return_value = openers

    ListView(o).open_row("QA Dept")

    o._click_target.assert_called_once_with(matched.first)
    o._wait_view.assert_called_once_with(".o_form_view")


def test_open_row_on_kanban_can_open_zero_without_link_falls_back_to_list_view():
    o, card, list_row, cells, opener, list_btn = (MagicMock() for _ in range(6))
    o.current_view.side_effect = ["kanban", "list"]
    o.action_xmlid = "x.kanban"
    o.screens = {"x.kanban": {"views": {"kanban": {"attrs": {"can_open": "0"}}}}}
    card.inner_text.return_value = "Dept A"
    card.get_attribute.return_value = "o_kanban_record"
    card.locator.return_value.count.return_value = 0
    list_row.inner_text.return_value = "Dept A"
    list_row.get_attribute.return_value = "o_data_row"
    opener.count.return_value = 0
    cells.filter.return_value.count.return_value = 1
    list_row.locator.side_effect = lambda sel: opener if "open_form_view" in sel else cells

    def vis(selector, root=None, timeout=3.0):
        if "o_dropdown_kanban" in selector:
            return []
        if selector == ".o_cp_switch_buttons button.o_list":
            return [list_btn]
        if selector == f".o_list_view{TOP_LEVEL}":
            return []
        return [list_row] if o._click_target.called else [card]

    o.visible.side_effect = vis

    ListView(o).open_row("Dept A")

    assert o._click_target.call_args_list == [call(list_btn), call(cells.filter.return_value.first)]


def test_open_row_dispatches_to_hierarchy_and_switches_from_calendar_initial_view():
    o = MagicMock()
    o.current_view.return_value = "hierarchy"
    view = ListView(o)
    view.hierarchy_open = MagicMock()
    view.open_row("HQ")
    view.hierarchy_open.assert_called_once_with("HQ")

    o2, row, btn, opener, cells = (MagicMock() for _ in range(5))
    o2.current_view.return_value = "calendar"
    o2.action_view_modes = ["calendar", "list", "form"]
    row.inner_text.return_value = "Sprint Review"
    row.get_attribute.return_value = "o_data_row"
    opener.count.return_value = 0
    cells.filter.return_value.count.return_value = 1
    row.locator.side_effect = lambda sel: opener if "open_form_view" in sel else cells
    o2.visible.side_effect = [[btn], [], [btn], [row]]
    ListView(o2).open_row("Sprint Review")
    assert o2._click_target.call_args_list == [call(btn), call(cells.filter.return_value.first)]


def test_select_row_uses_kanban_select_on_kanban_view():
    o = MagicMock()
    o.visible.side_effect = [[], [MagicMock()], [MagicMock()]]
    view = ListView(o)
    view.kanban_select = MagicMock()

    view.select_row("Dept A", selected=True)

    view.kanban_select.assert_called_once_with("Dept A", selected=True)


def test_where_rules_waits_for_search_facet_before_settle():
    o, menu, dialog, first, apply, facets = (MagicMock() for _ in range(6))
    o.visible.side_effect = [[MagicMock()], [MagicMock()], [menu], [dialog], [first], [apply]]
    dialog.is_visible.return_value = False
    facets.count.side_effect = [0, 0, 1]
    o.page.locator.return_value = facets
    view = ListView(o)
    view._edit_rule = MagicMock()

    view.where_rules([("name", "ilike", "QA11")])

    dialog.wait_for.assert_called_once_with(state="hidden", timeout=3000)
    assert facets.count.call_count == 3
    o.settle.assert_called_once()


def test_search_chooses_the_option_when_a_selection_suggestion_only_expands_and_reports_a_search_that_filters_nothing():
    """Odoo 19: 'Search Status for: x' on a selection field expands into the options; the facet appears when one is chosen."""
    from oqa.ui.errors import ToolError

    def facets_that(after_click):
        state = {"clicked": []}
        facets = MagicMock()
        facets.count.side_effect = lambda: len(state["facets"])
        facets.all.side_effect = lambda: [MagicMock(inner_text=MagicMock(return_value=t)) for t in state["facets"]]
        state["facets"] = []
        return facets, state, after_click

    facets, state, _ = facets_that(None)
    parent, child = MagicMock(), MagicMock()
    parent.inner_text.return_value, child.inner_text.return_value = "Search Status for: Ticket Created", "Ticket Created"
    root = MagicMock()
    root.locator.return_value.first = MagicMock()
    page = MagicMock()
    page.locator.return_value = facets
    o = MagicMock()
    o.page = page

    def visible(selector, scope, timeout=None):
        return [parent] if len(state["clicked"]) == 0 else [parent, child]

    o.visible.side_effect = visible
    o._click_target.side_effect = lambda element: (state["clicked"].append(element), state["facets"].append("Status Ticket Created") if element is child else None)
    list_view = ListView(o)
    root.locator.side_effect = lambda selector: facets if "facet" in selector else MagicMock(first=MagicMock())
    list_view._search(root, "Status", "Ticket Created")
    assert state["clicked"] == [parent, child] and state["facets"] == ["Status Ticket Created"]

    facets2, state2, _ = facets_that(None)
    o2 = MagicMock()
    o2.visible.side_effect = lambda selector, scope, timeout=None: [parent]
    o2._click_target.side_effect = lambda element: None
    root2 = MagicMock()
    root2.locator.side_effect = lambda selector: facets2 if "facet" in selector else MagicMock(first=MagicMock())
    with pytest.raises(ToolError, match="added no filter"):
        ListView(o2)._search(root2, "Status", "Ticket Created")


def test_search_on_a_plain_field_that_adds_its_facet_at_once_is_not_reported_as_empty():
    state = {"facets": []}
    facets = MagicMock()
    facets.count.side_effect = lambda: len(state["facets"])
    facets.all.side_effect = lambda: [MagicMock(inner_text=MagicMock(return_value=t)) for t in state["facets"]]
    item = MagicMock()
    item.inner_text.return_value = "Search Subject for: AUTO_TEST"
    o = MagicMock()
    o.visible.side_effect = lambda selector, scope, timeout=None: [item]
    o._click_target.side_effect = lambda element: state["facets"].append("Subject AUTO_TEST")
    root = MagicMock()
    root.locator.side_effect = lambda selector: facets if "facet" in selector else MagicMock(first=MagicMock())
    ListView(o)._search(root, "Subject", "AUTO_TEST")
    assert state["facets"] == ["Subject AUTO_TEST"]


@pytest.mark.parametrize("pager, more", [("1-80 / 140", True), ("81-140 / 140", True), ("1-72 / 72", False), ("1-80 / 1,000+", True), ("1 / 1", False)])
def test_one_page_of_a_longer_list_proves_neither_presence_nor_absence(monkeypatch, pager, more):
    monkeypatch.setattr("oqa.ui.expect.FIND_S", 0.01)
    row, counter = MagicMock(), MagicMock()
    row.inner_text.return_value = "Consulting"
    counter.locator.return_value.inner_text.return_value = pager
    o = Expects()
    o.scope, o._check, o.shot, o.diagnose = MagicMock(), MagicMock(), MagicMock(), MagicMock(return_value={})
    o.visible = lambda selector, *a, **kw: [counter] if "o_pager_counter" in selector else [row]
    o.list = MagicMock(search_row=MagicMock(return_value=False))
    assert o.expect_rows(contains=["Consulting"]) == ["Consulting"]
    with pytest.raises(ToolError if more else ExpectFailed):
        o.expect_rows(contains=["Hidden"])
    if more:
        with pytest.raises(ToolError, match="Search for the record first"):
            o.expect_rows(absent=["Hidden"])
    else:
        o.expect_rows(absent=["Hidden"])
    with pytest.raises(ExpectFailed):
        o.expect_rows(absent=["Consulting"])
