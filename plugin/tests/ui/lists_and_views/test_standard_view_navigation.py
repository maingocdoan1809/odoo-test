from datetime import date, datetime
from unittest.mock import MagicMock, call

import pytest
from playwright.sync_api import TimeoutError as BrowserTimeout

from oqa.ui.activity import Activity
from oqa.ui.chatter import Chatter
from oqa.ui.controls import click_target
from oqa.ui.dialog import Dialog
from oqa.ui.errors import Blocked, ToolError
from oqa.ui.js import KANBAN_CARDS
from oqa.ui.listview import ListView
from oqa.ui.lines import Lines
from oqa.ui.navigation import open_window_action
from oqa.ui.record_views import LOAD_MORE
from oqa.ui.smart_buttons import BOX, BUTTONS, MORE
from oqa.ui.widgets import Form


def test_late_tooltip_is_retried_only_if_it_intercepted_the_click():
    page, target = MagicMock(), MagicMock()
    page.locator.return_value.count.return_value = 0
    target.click.side_effect = [BrowserTimeout("o-tooltip intercepts pointer events"), None]
    click_target(page, target)
    assert target.click.call_args_list == [call(timeout=3000), call(timeout=3000)]
    page.mouse.move.assert_called_once_with(0, 0)

    target.reset_mock()
    target.click.side_effect = BrowserTimeout("o-tooltip intercepts pointer events; performing click action")
    with pytest.raises(BrowserTimeout):
        click_target(page, target)
    target.click.assert_called_once_with(timeout=3000)


def test_date_picker_enter_does_not_send_escape_to_the_underlying_wizard():
    o, widget = MagicMock(), MagicMock()
    picker = widget.locator.return_value.first
    o.visible.return_value = []
    o.data.format_date.return_value = "12/05/2026"
    Form(o)._date(widget, "12/05/2026", "date")
    picker.press.assert_called_once_with("Enter")
    o.page.keyboard.press.assert_not_called()


def test_inline_editor_restores_previous_row_context_after_an_error():
    o, row, previous = (MagicMock() for _ in range(3))
    o.scope.return_value = o.page
    o.form.row = previous
    o.visible.return_value = [row]

    def set_fields(**fields):
        assert o.form.row is row
        raise ToolError("Invalid cell")

    o.form.set.side_effect = set_fields
    with pytest.raises(ToolError, match="Invalid cell"):
        ListView(o).inline_set(name="Test")
    assert o.form.row is previous


def test_picker_page_uses_only_the_active_picker_pager():
    o, root, pager = (MagicMock() for _ in range(3))
    dialog = Dialog(o)
    dialog._record_list = MagicMock(return_value=root)
    o.list._pager.return_value = pager
    o.list._read_page.return_value = (81, 160, 180)

    dialog.page("next")
    assert dialog.page_range(exact=True) == (81, 160, 180)
    assert o.list._pager.call_args_list == [call(root), call(root)]
    o.list._move_page.assert_called_once_with(pager, "next")
    o.list._read_page.assert_called_once_with(pager, True)


def test_activity_wizard_waits_for_deadline_in_the_active_dialog():
    o, dialog = MagicMock(), MagicMock()
    o.visible.return_value = [dialog]
    assert Activity(o)._wizard() is dialog
    selector, root = o.visible.call_args.args[:2]
    assert "[name='date_deadline']" in selector and ".o_inactive_modal" in selector
    assert root is o.page and o.visible.call_args.kwargs["timeout"] == 4


def test_hierarchy_expansion_does_not_toggle_an_already_expanded_node():
    o, node, control = (MagicMock() for _ in range(3))
    view = ListView(o)
    view._hierarchy_node = MagicMock(return_value=node)
    view._view_one = MagicMock(return_value=control)
    control.get_attribute.return_value = "btn btn-secondary"
    view.hierarchy_expand("Manager")
    o._click_target.assert_not_called()


def test_calendar_can_expand_the_quick_editor_to_the_native_form():
    o, slot, editor, edit = (MagicMock() for _ in range(4))
    view = ListView(o)
    view._calendar_slot = MagicMock(return_value=slot)
    view._view_one = MagicMock(side_effect=[editor, edit])
    o.visible.return_value = [editor]

    view.calendar_new(date(2026, 10, 15), form=True)

    slot.click.assert_called_once()
    o._click_target.assert_called_once_with(edit)
    o._wait_view.assert_called_once_with(".o_form_view")


def test_calendar_interpolates_the_quarter_hour_between_rendered_rows():
    o, calendar, column, lanes, lane = (MagicMock() for _ in range(5))
    view = ListView(o)
    view._calendar = MagicMock(return_value=calendar)
    view._view_one = MagicMock(return_value=column)
    calendar.locator.return_value = lanes
    lanes.evaluate_all.return_value = ["09:00:00", "09:30:00", "10:00:00"]
    lanes.nth.return_value = lane
    lane.bounding_box.return_value = {"y": 120, "height": 24}

    assert view._time_slot(datetime(2026, 10, 15, 9, 45), scroll=True) == (column, lane, 132, 3)
    lanes.nth.assert_called_once_with(1)
    lane.scroll_into_view_if_needed.assert_called_once_with(timeout=3000)

    with pytest.raises(ToolError, match="15-minute boundary"):
        view._time_point(datetime(2026, 10, 15, 9, 44))


def test_calendar_timed_creation_reads_pointer_positions_after_the_evidence_scroll():
    o, lane = MagicMock(), MagicMock()
    view = ListView(o)
    start, end = datetime(2026, 10, 15, 9), datetime(2026, 10, 15, 10)
    view._time_slot = MagicMock(return_value=(None, lane, 100, 3))
    view._view_one = MagicMock()
    view._calendar_pointer_drag = MagicMock()
    def point(when, **options):
        o.shot.assert_called_once_with(f"Create calendar event on {start}", [lane])
        return (300, 120) if when == start else (300, 165)
    view._time_point = MagicMock(side_effect=point)

    view.calendar_new(start, until=end)

    view._calendar_pointer_drag.assert_called_once_with((300, 120), (300, 165))
    view._time_point.assert_any_call(start, scroll=False, free=True)


def test_kanban_quick_fields_reads_only_editable_widgets_from_its_editor():
    o, group, editor, widget = (MagicMock() for _ in range(4))
    view = ListView(o)
    view._kanban_quick_open = MagicMock(return_value=(group, editor))
    widget.get_attribute.return_value = "display_name"
    o.visible.return_value = [widget, widget]

    assert view.kanban_quick_fields("Department") == ["display_name"]
    o.visible.assert_called_once_with(".o_field_widget[name]:not(.o_readonly_modifier)", editor, timeout=0)


def test_search_sidebar_distinguishes_category_state_from_checkbox_state():
    o, option, checkbox = (MagicMock() for _ in range(3))
    option.locator.return_value = checkbox
    view = ListView(o)
    view._panel_option = MagicMock(return_value=option)

    checkbox.count.return_value = 0
    option.get_attribute.return_value = "list-group-item active"
    assert view._panel_active(option)
    with pytest.raises(ToolError, match="All option"):
        view.panel_select("Department", "IT", enabled=False)
    o._click_target.assert_not_called()

    checkbox.count.return_value = 1
    checkbox.is_checked.return_value = True
    view.panel_select("Category", "Travel", enabled=False)
    option.locator.assert_called_with("label")
    o._click_target.assert_called_once()


def test_bulk_edit_refuses_to_include_a_preexisting_selection():
    o = MagicMock()
    view = ListView(o)
    view._inline_idle = MagicMock()
    view.selection_count = MagicMock(return_value=1)
    view._select = MagicMock()
    with pytest.raises(ToolError, match="Clear the current list selection"):
        view.bulk_edit(["One", "Two"], "efficiency", 150)
    view._select.assert_not_called()


def test_date_range_checks_date_order_before_opening_the_picker():
    o = MagicMock()
    form = Form(o)
    form._date_range_widget = MagicMock()
    form._type = MagicMock(return_value="date")
    form._date_range_picker = MagicMock()
    o.data.parse_date.side_effect = lambda value, _with_time: value
    with pytest.raises(ToolError, match="date range.*start"):
        form.set_date_range("date_start", date(2026, 10, 31), date(2026, 10, 1))
    form._date_range_picker.assert_not_called()
    o._click_target.assert_not_called()


def test_choosing_the_current_status_leaves_the_record_alone():
    o, button = MagicMock(), MagicMock()
    form = Form(o)
    form._statusbar = MagicMock()
    o.visible.return_value = [button]
    button.inner_text.return_value = "Ready"
    button.get_attribute.return_value = "step"

    form.status_choose("stage_id", "Ready")

    o._click_target.assert_not_called()


def test_status_step_can_be_selected_from_the_native_overflow_menu():
    o, bar, current, toggle, menu, item = (MagicMock() for _ in range(6))
    form = Form(o)
    form._statusbar = MagicMock(return_value=bar)
    current.inner_text.return_value = "Ready"
    toggle.get_attribute.return_value = "false"
    item.inner_text.return_value = "Waiting"
    o.visible.side_effect = [[], [current], [toggle], [menu], [item]]

    form.status_choose("stage_id", "Waiting")

    assert o._click_target.call_args_list == [call(toggle), call(item)]


def test_empty_chatter_attachment_list_does_not_open_the_file_chooser():
    o, root, panel, button = (MagicMock() for _ in range(4))
    chatter = Chatter(o)
    chatter._root = MagicMock(return_value=root)
    chatter._one = MagicMock(return_value=button)
    root.locator.return_value = panel
    panel.count.return_value = 0
    button.locator.return_value.count.return_value = 0

    assert chatter.attachments() == []

    button.locator.assert_called_once_with("sup")
    o._click_target.assert_not_called()


def test_chatter_search_filter_uses_its_displayed_label():
    o, root, toggle, menu, item = (MagicMock() for _ in range(5))
    chatter = Chatter(o)
    chatter._one = MagicMock(side_effect=[toggle, menu])
    toggle.get_attribute.return_value = "false"
    item.inner_text.return_value = "Tracked Changes"
    item.locator.return_value.is_checked.return_value = False
    o.visible.return_value = [item]

    assert chatter._search_button(root, "Tracked Changes") is item
    o._click_target.assert_called_once_with(toggle)


def test_embedded_pager_uses_the_named_widget_instead_of_the_main_form():
    o, widget, pager = (MagicMock() for _ in range(3))
    lines = Lines(Form(o))
    lines._field = MagicMock(return_value=widget)
    lines._kind = MagicMock(return_value="list")
    o.visible.return_value = [pager]
    o.list._read_page.return_value = (41, 46, 46)

    lines.page("order_line", "next")
    assert lines.page_range("order_line", exact=True) == (41, 46, 46)

    o.visible.assert_called_with(".o_x2m_control_panel .o_pager", widget, timeout=0)
    o.list._move_page.assert_called_once_with(pager, "next")
    o.list._read_page.assert_called_once_with(pager, True)


@pytest.mark.parametrize("model,expected", [("sale.report", Blocked), ("mail.message", ToolError)])
def test_failed_view_distinguishes_odoo_errors_from_missing_controls(model, expected):
    o = MagicMock()
    o.rpc.url = "http://localhost:8069"
    o.page.url = o.rpc.url + "/odoo/discuss"
    o._action_url.return_value = "/odoo/action-42"
    response = MagicMock(url=f"{o.rpc.url}/web/dataset/call_kw/{model}/formatted_read_group")
    response.json.return_value = {"error": {"data": {"message": "time zone not recognized"}}}

    def failed_view():
        o.page.on.call_args.args[1](response)
        raise ToolError("screen did not open")

    o._wait_view.side_effect = failed_view
    with pytest.raises(expected, match="time zone not recognized" if expected is Blocked else "screen did not open"):
        open_window_action(o, "sale.action_order_report_all", {"id": 42, "res_model": "sale.report"}, None)
    o.page.remove_listener.assert_called_once_with("response", o.page.on.call_args.args[1])


@pytest.mark.parametrize("redirect_twice", [False, True])
def test_window_action_retries_discuss_once_and_preserves_debug(redirect_twice):
    o = MagicMock()
    o.rpc.url = "http://localhost:8069"
    o.page.url = f"{o.rpc.url}/odoo/contacts?debug=1"
    o._action_url.return_value = "/odoo/action-63/17"
    discuss = f"{o.rpc.url}/odoo/discuss?debug=1"
    target = f"{o.rpc.url}/odoo/action-63/17?debug=1"
    destinations = iter([discuss, discuss if redirect_twice else target])
    o.diagnose.return_value = {}

    def wait_view():
        o.page.url = next(destinations)

    o._wait_view.side_effect = wait_view
    action = {"id": 63, "type": "ir.actions.act_window", "res_model": "res.country.group"}
    if redirect_twice:
        with pytest.raises(ToolError, match="to Discuss after retrying"):
            open_window_action(o, "base.action_country_group", action, 17)
    else:
        open_window_action(o, "base.action_country_group", action, 17)
        assert o.page.url == target
    assert o.page.goto.call_args_list == [call(target, wait_until="domcontentloaded", timeout=30000)] * 2


@pytest.mark.parametrize(("path", "expected"), [
    ("/odoo/action-55/34/res.partner/91?debug=1", 91),
    ("/web#action=55&id=34", 34),
    ("/odoo/action-55/34/action-56?debug=1", None),
])
def test_record_id_tracks_the_active_form_in_nested_navigation(path, expected):
    o = MagicMock()
    o.page.url = f"http://localhost:8069{path}"
    assert Form(o).record_id() == expected


def test_kanban_load_more_uses_the_requested_columns_control():
    o, group, button = (MagicMock() for _ in range(3))
    group.get_attribute.return_value = "o_kanban_group"
    group.locator.return_value.evaluate.return_value = "Ready"
    button.inner_text.return_value = "Load more... (2 remaining)"
    button.is_enabled.return_value = True
    view = ListView(o)
    view._kanban_group = MagicMock(return_value=group)
    o.visible.side_effect = [[button], [object()], [button], [], [object()] * 3]

    assert view.kanban_load_more("Ready") == {
        "name": "Ready", "expanded": True, "loaded": 3, "remaining": 0, "can_load_more": False,
    }
    assert all(root is group for _, root in (item.args for item in o.visible.call_args_list))
    assert o.visible.call_args_list[1] == call(KANBAN_CARDS, group, timeout=0)
    assert o.visible.call_args_list[2] == call(LOAD_MORE, group, timeout=1)
    o._click_target.assert_called_once_with(button)


def test_smart_buttons_reads_and_closes_its_overflow_menu():
    o, box, toggle, menu, visible, extra = (MagicMock() for _ in range(6))
    toggle.get_attribute.side_effect = ["false", "true"]
    o.visible.side_effect = [[box], [visible], [toggle], [menu], [extra]]
    form = Form(o)
    form._smart_info = MagicMock(side_effect=[{"label": "Sales"}, {"label": "Invoices"}])

    assert form.smart_buttons() == [{"label": "Sales"}, {"label": "Invoices"}]
    assert o.visible.call_args_list == [
        call(BOX, o.scope(), timeout=1),
        call(BUTTONS, box, timeout=0),
        call(".o_button_more", box, timeout=0),
        call(MORE, o.page),
        call(BUTTONS, menu, timeout=0),
    ]
    assert o._click_target.call_args_list == [call(toggle), call(toggle)]


def test_reorder_leaves_rows_alone_when_they_are_already_adjacent():
    o, widget, one, two = (MagicMock() for _ in range(4))
    lines = Lines(Form(o))
    lines._field = MagicMock(return_value=widget)
    lines._kind = MagicMock(return_value="list")
    lines._positioned_item = MagicMock(side_effect=[(0, one), (1, two)])
    o.visible.return_value = []

    lines.reorder("order_line", "One", before="Two")

    o.page.mouse.down.assert_not_called()
