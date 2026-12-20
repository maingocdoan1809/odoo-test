"""Operate the native Odoo Properties field and its definition editor."""
from datetime import date, datetime
import re

from playwright.sync_api import expect
from .errors import ToolError, norm

PROPERTY_WIDGET = ".o_field_properties:not(.o_field_x2many *)"
PROPERTY_ROW = ".o_property_field:not(.o_property_folded)"
PROPERTY_LABEL = ".o_field_property_label"
PROPERTY_VALUE = ".o_property_field_value"
DEFINITION = ".o_popover .o_field_property_definition, .modal .o_field_property_definition"
DEFINITION_LABEL = ".o_field_property_definition_header"
ADD_PROPERTY = ".o_field_property_add button"
EDIT_PROPERTY = ".o_field_property_open_popover"


def _label(item):
    return norm(item.locator(f"{PROPERTY_LABEL} > :is(span, .o_field_property_empty_label)").inner_text())


class Properties:
    def _properties_widget(self, field, *, editable=False):
        widget = self.widget(field, for_read=not editable)
        if "o_field_properties" not in (widget.get_attribute("class") or "").split():
            raise ToolError(f"{field!r} is not rendered as an Odoo Properties field.", self.o.diagnose())
        return widget

    def _property_row(self, field, label, *, editable=False):
        o = self.o
        widget = self._properties_widget(field, editable=editable)
        rows = [row for row in o.visible(PROPERTY_ROW, widget, timeout=0) if _label(row) == norm(label)]
        if len(rows) != 1:
            raise ToolError(f"Expected one visible property {label!r} in {field!r}, found {len(rows)}.", o.diagnose())
        return rows[0]

    def _property_value(self, field, row):
        value = row.locator(f"{PROPERTY_VALUE} > div")
        tags = value.locator(".o_tag:visible")
        if tags.count():
            return ", ".join(norm(tag) for tag in tags.all_inner_texts())
        return norm(self.read(field, value))

    def properties(self, field):
        """List the visible property labels and displayed values in one field."""
        widget = self._properties_widget(field)
        return [{"label": _label(row), "value": self._property_value(field, row)}
                for row in self.o.visible(PROPERTY_ROW, widget, timeout=0)]

    def property_value(self, field, label):
        """Read the displayed value of one uniquely labeled property."""
        return self._property_value(field, self._property_row(field, label))

    def property_set(self, field, label, value):
        """Set a property through its own rendered input or selection menu."""
        o = self.o
        row = self._property_row(field, label, editable=True)
        editor = row.locator(f"{PROPERTY_VALUE} > div")
        if self._property_value(field, row) == norm(value):
            return
        o.shot(f"Set property {label}", [row])
        checkbox = o.visible("input[type=checkbox]", editor, timeout=0)
        choices = o.visible("select", editor, timeout=0)
        autocomplete = o.visible(".o-autocomplete input[role=combobox]", editor, timeout=0)
        if checkbox:
            if type(value) is not bool or len(checkbox) != 1:
                raise ToolError(f"Property {label!r} requires a Boolean value.", o.diagnose())
            checkbox[0].set_checked(value, timeout=3000)
        elif choices:
            if len(choices) != 1:
                raise ToolError(f"Property {label!r} has no unique selection control.", o.diagnose())
            self._select(editor, label, value)
        elif autocomplete:
            control = self._visual_one(f"{label} relation", ".o-autocomplete input[role=combobox]", editor)
            if not control.is_editable():
                raise ToolError(f"Property {label!r} is read-only.", o.diagnose())
            for choice in (value if isinstance(value, (list, tuple)) else [value]):
                o.control._choose_autocomplete(label, choice, control)
        elif isinstance(value, date):
            self._date(editor, value, "datetime" if isinstance(value, datetime) else "date")
        else:
            control = self._visual_one(f"{label} input", "input:not([type=hidden]), textarea, [contenteditable=true]", editor)
            if not control.is_editable():
                raise ToolError(f"Property {label!r} is read-only.", o.diagnose())
            control.fill(str(value), timeout=3000)
            control.blur(timeout=3000)
        o.settle()

    def _open_property_tools(self, widget):
        o = self.o
        if o.visible(ADD_PROPERTY, widget, timeout=0):
            return
        if len(o.visible(PROPERTY_WIDGET, o.scope(), timeout=0)) != 1:
            raise ToolError("Edit Properties needs one visible Properties field in the active form.", o.diagnose())
        o._open_actions()
        items = o.visible(":is(.o-dropdown--menu, .dropdown-menu) .dropdown-item:has(.fa-cogs)", o.page, timeout=1)
        if len(items) > 1:
            raise ToolError("Found multiple property editor actions.", o.diagnose())
        o.action_menu(norm(items[0].inner_text()) if items else "Edit Properties")

    def _property_definition(self):
        return self._visual_one("property definition editor", DEFINITION, self.o.page, timeout=2)

    def _edit_property_definition(self, field, label):
        o = self.o
        row = self._property_row(field, label, editable=True)
        self._open_property_tools(self._properties_widget(field, editable=True))
        pencil = self._visual_one(f"{label} property Edit", EDIT_PROPERTY, row, timeout=2)
        o.shot(f"Edit definition of property {label}", [row, pencil])
        o._click_target(pencil)
        return self._property_definition()

    def _name_property(self, editor, label):
        o = self.o
        name = self._visual_one("property Label", DEFINITION_LABEL, editor)
        name.fill(label, timeout=3000)
        name.blur(timeout=3000)
        o.settle()
        return name

    def _property_choice_options(self, editor, choices):
        o = self.o
        add = self._visual_one("Add a Value", ".o_field_property_selection button:not([title])", editor)
        for choice in choices:
            o._click_target(add)
            option = self._visual_one("new property choice", ".o_field_property_selection_option input:focus", editor, timeout=2)
            option.fill(choice, timeout=3000)
            option.blur(timeout=3000)
            o.settle()

    def property_add(self, field, label, *, type_label=None, choices=()):
        """Add a property and set its displayed label and field type."""
        o = self.o
        label = norm(label)
        if not isinstance(choices, (list, tuple)):
            raise ToolError("Property choices must be a list of labels.")
        choices = [norm(choice) for choice in choices]
        if not all(choices) or len(set(choices)) != len(choices):
            raise ToolError("Property choices must have nonempty and unique labels.")
        self._check_new_property_label(field, label)
        widget = self._properties_widget(field, editable=True)
        if o.visible(DEFINITION, o.page, timeout=0):
            raise ToolError("Close the current property definition before adding another.", o.diagnose())
        self._open_property_tools(widget)
        if not o.visible(DEFINITION, o.page, timeout=0):
            add = self._visual_one("Add Property", ADD_PROPERTY, widget, timeout=2)
            o.shot(f"Add property {label}", [add])
            o._click_target(add)
        editor = self._property_definition()
        name = self._name_property(editor, label)
        type_button = self._visual_one("property Field Type", ".o_field_property_definition_type button", editor)
        if type_label is not None and norm(type_button.get_attribute("title")) != norm(type_label):
            o._click_target(type_button)
            types = o.visible(".o_field_property_definition_type_menu [role=menuitem]", o.page)
            matches = [item for item in types if norm(item.inner_text()) == norm(type_label)]
            if len(matches) != 1:
                raise ToolError(f"Property type {type_label!r} is unavailable.", o.diagnose())
            o._click_target(matches[0])
            title = re.compile(r"^\s*" + r"\s+".join(map(re.escape, norm(type_label).split())) + r"\s*$")
            try:
                expect(type_button).to_have_attribute("title", title, timeout=3000)
            except AssertionError as err:
                raise ToolError(f"Property type {type_label!r} was not selected.", o.diagnose()) from err
        if choices:
            self._property_choice_options(editor, choices)
        name.press("Enter", timeout=3000)
        editor.wait_for(state="hidden", timeout=3000)
        self._property_row(field, label)

    def _check_new_property_label(self, field, label):
        if not label or any(item["label"] == label for item in self.properties(field)):
            raise ToolError(f"Property label {label!r} is empty or already in use in {field!r}.", self.o.diagnose())

    def property_rename(self, field, label, new_label):
        """Change a property's definition label without replacing its stored value."""
        new_label = norm(new_label)
        if norm(label) == new_label:
            self._property_row(field, label)
            return
        self._check_new_property_label(field, new_label)
        editor = self._edit_property_definition(field, label)
        self._name_property(editor, new_label).press("Enter", timeout=3000)
        editor.wait_for(state="hidden", timeout=3000)
        self._property_row(field, new_label)

    def property_remove(self, field, label, *, confirm):
        """Start deletion of a shared property definition and answer Odoo's dialog."""
        o = self.o
        if type(confirm) is not bool:
            raise ToolError("Set confirm to True or False to answer the property deletion dialog.")
        editor = self._edit_property_definition(field, label)
        remove = self._visual_one("property definition Delete", ".o_field_property_definition_delete", editor)
        o.shot(f"Remove property {label}", [remove])
        o._click_target(remove)
        o._answer_dialog(confirm)
        if confirm and any(item["label"] == norm(label) for item in self.properties(field)):
            raise ToolError(f"Property {label!r} is still visible after deletion.", o.diagnose())
