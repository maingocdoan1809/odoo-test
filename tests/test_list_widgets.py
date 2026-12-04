from unittest.mock import MagicMock

from oqa.ui.expect import Expects
from oqa.ui.js import RECORDS
from oqa.ui.listview import ListView
from oqa.ui.session import Odoo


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
    option.click.assert_called_once()
    o.rpc.fields.assert_not_called()


def test_expect_rows_checks_visible_kanban_records():
    expectations = Expects()
    card = MagicMock()
    card.inner_text.return_value = "Consulting"
    expectations.visible = MagicMock(return_value=[card])
    expectations.page = MagicMock()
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
    o._answer_dialog.side_effect = lambda confirm, required: Odoo._answer_dialog(o, confirm, required=required)

    Odoo.action_menu(o, "Archive", confirm=True)
    item.click.assert_called_once()
    assert o.visible.call_args.args[1] is dialog
    button.click.assert_called_once()


def test_click_can_activate_a_notebook_tab_by_its_accessible_label():
    o, tab = MagicMock(), MagicMock()
    tab.inner_text.return_value = "Other Info"
    o.visible.return_value = [tab]
    Odoo.click(o, label="Other Info")
    assert "[role=tab]" in o.visible.call_args.args[0]
    o._click_target.assert_called_once_with(tab)


def test_import_file_opens_the_preview_through_the_control_panel_upload():
    o, menu = MagicMock(), MagicMock()
    menu.inner_text.return_value = "Import"
    o.visible.side_effect = [[], [MagicMock()], [], [], [menu]]
    ListView(o).import_file("products.csv")
    o._open_actions.assert_called_once()
    o._click_target.assert_called_once_with(menu)
    assert "button.o_import_file" in o.page.locator.call_args.args[0]
    o.page.locator.return_value.first.set_input_files.assert_called_once_with("products.csv", timeout=3000)
    assert o._wait_view.call_count == 2
    o._wait_view.assert_called_with(".o_import_data_content")


def test_view_switch_uses_the_technical_type():
    o, button = MagicMock(), MagicMock()
    o.visible.side_effect = [[], [button]]
    ListView(o).switch("list")
    assert o.visible.call_args.args[0] == ".o_cp_switch_buttons button.o_list"
    button.click.assert_called_once()
    o._wait_view.assert_called_once_with(".o_list_view")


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
