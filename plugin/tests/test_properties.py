from unittest.mock import MagicMock, call

import pytest

from oqa.ui.errors import ToolError
from oqa.ui import properties
from oqa.ui.properties import PROPERTY_ROW, Properties


def test_property_set_checks_only_the_checkbox_in_its_own_row():
    form = Properties()
    form.o, row, checkbox = (MagicMock() for _ in range(3))
    form._property_row = MagicMock(return_value=row)
    form._property_value = MagicMock(return_value="False")
    form.o.visible.side_effect = [[checkbox], [], []]

    form.property_set("product_properties", "Review needed", True)

    form._property_row.assert_called_once_with("product_properties", "Review needed", editable=True)
    checkbox.set_checked.assert_called_once_with(True, timeout=3000)


def test_duplicate_property_labels_fail_before_an_editor_can_change_any_value():
    form = Properties()
    form.o, widget, first, second = (MagicMock() for _ in range(4))
    form._properties_widget = MagicMock(return_value=widget)
    form.o.visible.return_value = [first, second]
    form.o.diagnose.return_value = {}
    for row in (first, second):
        row.locator.return_value.inner_text.return_value = "Notes"

    with pytest.raises(ToolError, match="found 2"):
        form.property_set("product_properties", "Notes", "New value")

    form.o.visible.assert_called_once_with(PROPERTY_ROW, widget, timeout=0)
    form.o.shot.assert_not_called()


def test_property_removal_checks_that_the_label_exists_before_opening_shared_edit_tools():
    form = Properties()
    form.o = MagicMock()
    form._property_row = MagicMock(side_effect=ToolError("Missing property"))
    form._open_property_tools = MagicMock()

    with pytest.raises(ToolError, match="Missing property"):
        form.property_remove("product_properties", "Missing", confirm=True)

    form._property_row.assert_called_once_with("product_properties", "Missing", editable=True)
    form._open_property_tools.assert_not_called()


def test_empty_or_duplicate_selection_labels_are_rejected_before_the_form_changes():
    form = Properties()
    form.o = MagicMock()
    form._check_new_property_label = MagicMock()

    for choices in [["Ready", " Ready "], [" "]]:
        with pytest.raises(ToolError, match="nonempty and unique"):
            form.property_add("product_properties", "State", type_label="Selection", choices=choices)

    form._check_new_property_label.assert_not_called()
    assert call.action_menu("Edit Properties") not in form.o.mock_calls


def test_property_editor_uses_the_current_action_label_from_the_form_menu():
    form = Properties()
    form.o, widget, action = (MagicMock() for _ in range(3))
    form.o.visible.side_effect = [[], [widget], [action]]
    action.inner_text.return_value = "Chỉnh sửa thuộc tính"

    form._open_property_tools(widget)

    form.o._open_actions.assert_called_once_with()
    form.o.action_menu.assert_called_once_with("Chỉnh sửa thuộc tính")


def test_property_type_waits_for_the_rendered_selection_before_adding_choices(monkeypatch):
    form = Properties()
    form.o, editor, button, option, label = (MagicMock() for _ in range(5))
    form._properties_widget = MagicMock()
    form._check_new_property_label = MagicMock()
    form._open_property_tools = MagicMock()
    form._property_definition = MagicMock(return_value=editor)
    form._name_property = MagicMock(return_value=label)
    form._visual_one = MagicMock(return_value=button)
    form._property_choice_options = MagicMock()
    form._property_row = MagicMock()
    button.get_attribute.return_value = "Text"
    option.inner_text.return_value = "Selection"
    form.o.visible.side_effect = [[], [editor], [option]]
    expectation = MagicMock()
    monkeypatch.setattr(properties, "expect", expectation)
    expectation.return_value.to_have_attribute.side_effect = lambda *args, **kw: (
        form._property_choice_options.assert_not_called()
    )

    form.property_add("properties", "State", type_label="Selection", choices=["Ready"])

    expectation.assert_called_once_with(button)
    form._property_choice_options.assert_called_once_with(editor, ["Ready"])
