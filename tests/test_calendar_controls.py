from datetime import date, datetime, time
from unittest.mock import MagicMock, call

import pytest

from oqa.ui.errors import ToolError
from oqa.ui.listview import ListView


def test_calendar_goto_stops_when_paging_does_not_change_the_rendered_month():
    o = MagicMock()
    o.diagnose.return_value = {}
    view = ListView(o)
    view.calendar_scale = MagicMock()
    view.calendar_move = MagicMock()
    view._calendar_month_distance = MagicMock(return_value=-2)

    with pytest.raises(ToolError, match="did not advance"):
        view.calendar_goto(date(2026, 10, 10))

    view.calendar_scale.assert_called_once_with("month")
    view.calendar_move.assert_called_once_with("previous")


def test_calendar_delete_requires_an_explicit_boolean_before_opening_the_event():
    view = ListView(MagicMock())
    view.calendar_open = MagicMock()

    with pytest.raises(ToolError, match="confirm to True or False"):
        view.calendar_delete("Time Off", confirm="no")

    view.calendar_open.assert_not_called()


def test_calendar_filter_all_deselects_the_remaining_checked_values_in_a_partial_section():
    o, section, header, first, second = (MagicMock() for _ in range(5))
    view = ListView(o)
    view._calendar_filter_section = MagicMock(return_value=section)
    view._set_calendar_filter_section = MagicMock()
    view._view_one = MagicMock(return_value=header)
    view._calendar_set_checkbox = MagicMock()
    header.is_checked.return_value = False
    first.is_checked.return_value = True
    second.is_checked.return_value = False
    o.visible.side_effect = [[first], [first, second], []]

    view.calendar_filter_all("resource_id", enabled=False)

    assert view._calendar_set_checkbox.call_args_list == [call(first, False)]


def test_calendar_new_drags_to_the_inclusive_end_cell_for_a_date_range():
    o, first, last = (MagicMock() for _ in range(3))
    view = ListView(o)
    start, end = date(2026, 10, 8), date(2026, 10, 10)
    view._calendar_slot = MagicMock(side_effect=[first, last])
    view._view_one = MagicMock()

    view.calendar_new(start, until=end)

    assert view._calendar_slot.call_args_list == [call(start), call(end)]
    assert first.drag_to.call_args.args == (last,)
    first.click.assert_not_called()


def test_timed_creation_applies_explicit_search_before_dragging():
    o = MagicMock()
    view = ListView(o)
    start, end = (datetime(2026, 10, 8, hour) for hour in (10, 12))
    view._calendar = MagicMock()
    view._time_slot = MagicMock(return_value=(None, MagicMock(), 120, 2))
    view._time_point = MagicMock(return_value=(300, 120))
    view._view_one = MagicMock()
    view.search = MagicMock()
    view._calendar_pointer_drag = MagicMock()
    operations = MagicMock()
    operations.attach_mock(view.search, "search")
    operations.attach_mock(view._calendar_pointer_drag, "drag")

    view.calendar_new(start, until=end, search=("name", "new event"))

    assert operations.mock_calls == [call.search("name", "new event"), call.drag((300, 120), (300, 120))]


def test_time_point_preserves_the_minute_when_the_uncovered_x_is_off_center():
    column = MagicMock()
    column.bounding_box.return_value = {"x": 40, "width": 100}
    column.evaluate.return_value = 60
    view = ListView(MagicMock())
    view._time_slot = MagicMock(return_value=(column, None, 100, 3))

    assert view._time_point(datetime(2026, 10, 8, 10), free=True) == (60, 103)
    assert column.evaluate.call_args.args[1] == [40, 100, 103, True]


def test_calendar_resize_uses_the_native_start_handle_and_checks_the_new_slot():
    o, event, handle = (MagicMock() for _ in range(3))
    view = ListView(o)
    day = date(2026, 10, 8)
    start, earlier = (datetime.combine(day, time(hour)) for hour in (10, 9))
    view._calendar_matches = MagicMock(side_effect=[[event], [event]])
    view._time_slot = MagicMock()
    view._time_point = MagicMock(return_value=(300, 120))
    view._view_one = MagicMock(return_value=handle)
    view._drag_timed_event = MagicMock()
    event.evaluate.return_value = False
    handle.bounding_box.return_value = {"y": 130, "height": 8}

    view.calendar_resize("Time Off", on=start, since=earlier)

    view._view_one.assert_called_once_with(".fc-event-resizer-start", "calendar start resize handle", event)
    view._drag_timed_event.assert_called_once_with(handle, (300, 120), y=136)
    assert view._calendar_matches.call_args_list == [call("Time Off", start), call("Time Off", earlier)]


def test_calendar_resize_rejects_two_requested_edges_before_touching_the_event():
    day = date(2026, 10, 8)
    start = datetime.combine(day, time(10))
    view = ListView(MagicMock())
    view._calendar_matches = MagicMock()

    with pytest.raises(ToolError, match="Specify one"):
        view.calendar_resize("Time Off", on=start, since=start, until=start)

    view._calendar_matches.assert_not_called()
