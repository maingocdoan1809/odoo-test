from unittest.mock import MagicMock, call, patch

import pytest

from oqa.ui.activity import Activity
from oqa.ui.errors import ToolError
from oqa.ui.listview import ListView
from oqa.ui.record_views import CARD_SELECTION_POINT, PROGRESS_SEGMENT
from oqa.ui.view_checks import ViewChecks
from oqa.ui.widgets import Form


@pytest.mark.parametrize(("fields", "assignee_field"), [([object()], "activity_user_id"), ([], "user_id")])
def test_activity_schedule_uses_the_assignee_field_of_the_active_wizard(fields, assignee_field):
    o, wizard = MagicMock(), MagicMock()
    activity = Activity(o)
    activity.open_schedule = MagicMock()
    activity._wizard = MagicMock(return_value=wizard)
    activity._save = MagicMock()
    o.visible.return_value = fields

    activity.schedule("Review", assignee="Alex")

    assert o.form.set.call_args_list == [call(**{assignee_field: "Alex"}), call(summary="Review")]
    o.visible.assert_called_once_with(".o_field_widget[name='activity_user_id']", wizard, timeout=0)


def test_form_autocomplete_refuses_two_distinct_rows_with_the_same_label():
    o, field = MagicMock(), MagicMock()
    form = Form(o)
    form._options = MagicMock(return_value=["Alex", "Alex"])
    form._click_option = MagicMock()
    o.diagnose.return_value = {}

    with pytest.raises(ToolError, match="2 options have the same label"):
        form._pick(field, "activity_user_id", "Alex")

    field.locator.return_value.first.press.assert_called_once_with("Escape")
    form._click_option.assert_not_called()


def test_kanban_selection_uses_alt_and_leaves_an_already_selected_card_alone():
    o, card = MagicMock(), MagicMock()
    view = ListView(o)
    view._kanban_card = MagicMock(return_value=card)
    card.get_attribute.side_effect = ["o_kanban_record", "o_record_selected", "o_record_selected"]
    card.evaluate.return_value = {"x": 8, "y": 4}

    view.kanban_select("Task", group="Ready")
    view.kanban_select("Task", group="Ready")

    assert view._kanban_card.call_args_list == [call("Task", "Ready")] * 3
    card.evaluate.assert_called_once_with(CARD_SELECTION_POINT)
    card.click.assert_called_once_with(modifiers=["Alt"], position={"x": 8, "y": 4}, timeout=3000)


def test_kanban_selection_requires_a_card_area_that_is_not_an_embedded_control():
    o, card = MagicMock(), MagicMock()
    view = ListView(o)
    view._kanban_card = MagicMock(return_value=card)
    card.get_attribute.return_value = "o_kanban_record"
    card.evaluate.return_value = None
    o.diagnose.return_value = {}

    with pytest.raises(ToolError, match="No visible selection area"):
        view.kanban_select("Task")
    card.click.assert_not_called()


@pytest.mark.parametrize(("options", "visible"), [({}, True), ({"group": "Ready"}, True), ({}, False)])
def test_kanban_card_check_can_use_main_view_or_explicit_group(options, visible):
    checks, target, card = ViewChecks(), MagicMock(), MagicMock()
    checks.list = MagicMock()
    checks.list._kanban_scope.return_value = target
    checks.list._kanban_cards.return_value = [card] if visible else []
    checks._expect_view_value = MagicMock(return_value=visible)

    assert checks.expect_kanban_card("Company C", visible=visible, **options) is visible

    checks.list._kanban_scope.assert_called_once_with(options.get("group"))
    checks.list._kanban_cards.assert_called_once_with("Company C", target)
    assert checks._expect_view_value.call_args.args[1:] == (visible, visible, [card if visible else target])


def test_kanban_progress_reads_the_native_segment_tooltip_count_and_state():
    o, group, segment = (MagicMock() for _ in range(3))
    view = ListView(o)
    view._kanban_group = MagicMock(return_value=group)
    o.visible.return_value = [segment]
    attributes = {"aria-valuenow": "2", "aria-valuemax": "11", "data-tooltip": "2 Level 1 review",
                  "class": "progress-bar progress-bar-striped"}
    segment.get_attribute.side_effect = attributes.__getitem__

    assert view.kanban_progress("Ready") == [{"label": "Level 1 review", "count": 2, "total": 11, "active": True}]
    o.visible.assert_called_once_with(PROGRESS_SEGMENT, group, timeout=1)
    view.kanban_filter_progress("Ready", "Level 1 review")
    o._click_target.assert_not_called()


@pytest.mark.parametrize("enabled", [True, False])
def test_kanban_progress_waits_for_the_native_filter_state_after_clicking(enabled):
    o, segment = MagicMock(), MagicMock()
    view = ListView(o)
    view._kanban_segment = MagicMock(return_value=(segment, {"active": not enabled}))

    with patch("playwright.sync_api.expect") as browser_expect:
        view.kanban_filter_progress("Sales", "Planned", enabled=enabled)

    view._kanban_segment.assert_called_once_with("Sales", "Planned")
    o._click_target.assert_called_once_with(segment)
    browser_expect.assert_called_once_with(segment)
    assertion = browser_expect.return_value.to_have_class if enabled else browser_expect.return_value.not_to_have_class
    assert assertion.call_args.args[0].search("progress-bar-striped border")
    assert not assertion.call_args.args[0].search("progress-bar border")
    o.settle.assert_called_once()
