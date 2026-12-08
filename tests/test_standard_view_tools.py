from datetime import date
from unittest.mock import MagicMock, call

import pytest

from oqa import cli
from oqa.run import case
from oqa.ui.controls import Controls
from oqa.ui.dialog import Dialog
from oqa.ui.errors import ToolError
from oqa.ui.listview import ListView
from oqa.ui.transfers import ExportConfiguration
from oqa.ui.widgets import Form


def test_debug_preserves_query_and_refuses_to_reload_a_dirty_form():
    o = MagicMock()
    o.scope.return_value = o.page
    o.page.url = "http://localhost/odoo/orders?test=one#form"
    o.visible.side_effect = [[], [object()], [object()]]
    controls = Controls(o)
    controls.debug(True)
    o.page.goto.assert_called_once_with("http://localhost/odoo/orders?test=one&debug=1#form",
                                       wait_until="domcontentloaded", timeout=30000)
    with pytest.raises(ToolError, match="unsaved form"):
        controls.debug(False)
    assert o.page.goto.call_count == 1


def test_two_profiles_run_independently_and_propagate_a_blocked_result(tmp_path, monkeypatch, capsys):
    from argparse import Namespace

    run = MagicMock(side_effect=[
        {"verdict": "PASS", "error": "", "steps": []},
        {"verdict": "BLOCKED", "error": "Profile unavailable", "steps": []},
    ])
    monkeypatch.setattr(case, "run", run)
    args = Namespace(out=tmp_path, plan=None, ws="rtd", env="main", profile="admin", compare_profile=["staff"],
                     file="case.py", case=None, headed=False)
    assert cli.cmd_script(args) == 1
    assert [invocation.args[2:5] for invocation in run.call_args_list] == [
        ("admin", "case.py", tmp_path / "profile-1"), ("staff", "case.py", tmp_path / "profile-2"),
    ]
    assert "Profile unavailable" in capsys.readouterr().out


def test_clear_many2one_fills_the_active_input_and_rechecks_the_value():
    o, widget, field = (MagicMock() for _ in range(3))
    widget.get_attribute.return_value = "o_field_many2one"
    o.visible.side_effect = [[], [field]]
    form = Form(o)
    form._state_widgets = MagicMock(return_value=[widget])
    form.read = MagicMock(side_effect=["Previous selection", ""])
    form.clear_relation("partner_id")
    field.fill.assert_called_once_with("", timeout=3000)
    field.blur.assert_called_once_with(timeout=3000)
    assert form.read.call_args_list == [call("partner_id", widget), call("partner_id", widget)]


def test_remove_a_tag_targets_only_the_exact_tag_label():
    o, widget, wanted, other, delete = (MagicMock() for _ in range(5))
    wanted.inner_text.return_value = "Category"
    other.inner_text.return_value = "Category Other"
    wanted.locator.return_value = delete
    delete.count.return_value = 1
    o.visible.return_value = [other, wanted]
    form = Form(o)
    form._state_widgets = MagicMock(return_value=[widget])
    form.remove_tag("category_id", "Category")
    o._click_target.assert_called_once_with(delete)
    other.locator.assert_not_called()


def test_link_many_checks_all_distinct_rows_before_toggling_any_checkbox():
    o, widget, add, dialog, row = (MagicMock() for _ in range(5))
    o.rpc.fields.return_value = {"linked_ids": {"type": "many2many"}}
    lines = Form(o).lines
    lines._field = MagicMock(return_value=widget)
    lines._kind = MagicMock(return_value="list")
    lines._positioned_item = MagicMock(side_effect=[(0, row), (0, row)])
    o.visible.side_effect = [[add], [dialog]]

    with pytest.raises(ToolError, match="same dialog row"):
        lines.link_many("linked_ids", ["Alpha", "Alpha long"])

    o.list._select.assert_not_called()


def test_scoped_row_button_ignores_the_same_label_outside_the_selected_row():
    o, widget, row, button = (MagicMock() for _ in range(4))
    lines = Form(o).lines
    lines._field = MagicMock(return_value=widget)
    lines._kind = MagicMock(return_value="list")
    lines._positioned_item = MagicMock(return_value=(0, row))
    button.inner_text.return_value = "Details"
    o.visible.return_value = [button]
    lines.click("lines", "Record A", label="Details")
    o.visible.assert_called_once_with("button, [role=button]", row, timeout=0)
    o._click_target.assert_called_once_with(button)


def test_multi_record_dialog_selects_two_distinct_rows_and_confirms_once():
    o, dialog, first, second, select = (MagicMock() for _ in range(5))
    picker = Dialog(o)
    picker._record_list = MagicMock(return_value=dialog)
    o.visible.side_effect = [[select], [first, second], [select]]
    first.inner_text.return_value = "Alpha"
    second.inner_text.return_value = "Beta"
    picker.choose_records(["Alpha", "Beta"])
    assert o.list._select.call_args_list == [
        call(".o_list_record_selector input[type=checkbox]", first, True),
        call(".o_list_record_selector input[type=checkbox]", second, True),
    ]
    o._click_target.assert_called_once_with(select)
    dialog.element_handle.return_value.wait_for_element_state.assert_called_once_with("hidden", timeout=3000)


def test_filter_rule_follows_a_relation_and_formats_a_date_with_the_profile():
    o, node, picker, relation, child, operator, control = (MagicMock() for _ in range(7))
    o.visible.side_effect = [[picker], [relation], [child], [operator], [control]]
    operator.locator.return_value.evaluate_all.return_value = ['"="']
    control.get_attribute.return_value = "text"
    o.data.format_date.return_value = "12/04/2026"
    view = ListView(o)
    view._edit_rule(node, "partner_id.create_date", "=", date(2026, 12, 4))
    assert "data-name='partner_id'" in o.visible.call_args_list[1].args[0]
    assert "item_relation" in o.visible.call_args_list[1].args[0]
    assert "data-name='create_date'" in o.visible.call_args_list[2].args[0]
    control.fill.assert_called_once_with("12/04/2026", timeout=3000)
    o.data.format_date.assert_called_once_with(date(2026, 12, 4), with_time=False)


def test_export_configures_exact_field_order_in_the_active_dialog():
    o, root, radio, available, remove, add = (MagicMock() for _ in range(6))
    dialog = ExportConfiguration()
    dialog.o = o
    dialog._export_root = MagicMock(return_value=root)
    dialog._available_export = MagicMock(return_value=available)
    dialog.export_columns = MagicMock(side_effect=[["extra"], ["name"]])
    o.visible.side_effect = [[radio], [remove], [add]]
    dialog.export_configure(["name"], format="csv")
    radio.set_checked.assert_called_once_with(True, timeout=3000)
    assert o._click_target.call_args_list == [call(remove), call(add)]
    dialog._available_export.assert_called_once_with(root, "name")


def test_calendar_navigation_uses_the_calendar_control_not_the_sidebar_pager():
    o, calendar, control = (MagicMock() for _ in range(3))
    view = ListView(o)
    view._calendar = MagicMock(return_value=calendar)
    view.calendar_period = MagicMock(return_value="December 2026")
    o.visible.return_value = [control]
    assert view.calendar_move("previous") == "December 2026"
    o.visible.assert_called_once_with(".o_calendar_button_prev", calendar, timeout=1)
    o._click_target.assert_called_once_with(control)


def test_pivot_identifies_the_group_column_and_does_not_just_match_the_measure():
    o, table, row = (MagicMock() for _ in range(3))
    view = ListView(o)
    view._view_one = MagicMock(return_value=table)
    table.evaluate.return_value = {
        "measures": [{"path": []}, {"path": ["Total"], "header": {"label": "Amount"}},
                     {"path": ["Total", "North"], "header": {"label": "Amount"}}],
        "rows": [{"rowIndex": 1, "path": ["Total", "Hardware", "Sales"]},
                 {"rowIndex": 3, "path": ["Total", "Services", "Sales"]}],
    }
    table.locator.return_value.nth.return_value = row
    assert view._pivot_cell(("Services", "Sales"), "Amount", "North") == row.locator.return_value.nth.return_value
    table.locator.return_value.nth.assert_called_once_with(3)
    row.locator.return_value.nth.assert_called_once_with(2)
    with pytest.raises(ToolError, match="2 columns"):
        view._pivot_cell("Sales", "Amount")
    with pytest.raises(ToolError, match="2 rows"):
        view._pivot_cell("Sales", "Amount", "North")


def test_graph_sort_clears_only_the_active_order_button():
    o, graph, button = (MagicMock() for _ in range(3))
    view = ListView(o)
    view._view_one = MagicMock(side_effect=[graph, button])
    view.graph_settings = MagicMock(return_value={"sort": "descending"})
    view._report_click = MagicMock()

    view.graph_sort(None)

    assert view._view_one.call_args.args == (".o_graph_button.fa-sort-amount-desc", "graph sort control", graph)
    assert view._report_click.call_args.args[0] is button


def test_pie_tooltip_splits_count_from_share_and_keeps_other_parenthesized_values():
    o, cell = MagicMock(), MagicMock()
    view = ListView(o)
    cell.inner_text.return_value = "2 (66.67%)"
    assert view._graph_value_and_share(cell) == ("2", "66.67")
    cell.inner_text.return_value = "2 (est.)"
    assert view._graph_value_and_share(cell) == ("2 (est.)", None)
