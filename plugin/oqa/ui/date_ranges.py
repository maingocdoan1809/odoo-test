"""Read and edit the two controls of Odoo's native date range widget."""
import re

from .errors import ToolError, norm

ENDPOINTS = "input[data-field], button[data-field]"
PICKER = ".o_popover:has(.o_datetime_picker), .o_datetime_picker_popover"


class DateRanges:
    def _date_range_widget(self, name, *, editable=False):
        widget = self.widget(name, for_read=not editable)
        if "o_field_daterange" not in (widget.get_attribute("class") or "").split():
            raise ToolError(f"Field {name!r} does not render a date range.", self.o.diagnose())
        return widget

    def _date_range_values(self, widget):
        endpoints = f"{ENDPOINTS}, span.text-truncate[data-tooltip]"
        return tuple(norm(value) for value in widget.locator(endpoints).evaluate_all("""
            nodes => nodes.filter(node => node.getClientRects().length)
                .map(node => node instanceof HTMLInputElement ? node.value : node.dataset.tooltip || node.innerText)
        """))

    def date_range(self, name):
        """Read the visible endpoints in display order."""
        return self._date_range_values(self._date_range_widget(name))

    def _date_range_input(self, widget, field):
        o = self.o
        if not re.fullmatch(r"[A-Za-z_]\w*", field):
            raise ToolError(f"Invalid date range endpoint {field!r}.", o.diagnose())
        selector = f'input[data-field="{field}"]'
        inputs = o.visible(selector, widget, timeout=0)
        if not inputs:
            buttons = o.visible(f'button[data-field="{field}"]', widget, timeout=0)
            if len(buttons) == 1:
                o._click_target(buttons[0])
                inputs = o.visible(selector, widget)
        if len(inputs) != 1 or not inputs[0].is_editable():
            raise ToolError(f"Date range endpoint {field!r} has no editable input.", o.diagnose())
        return inputs[0]

    def _date_range_picker(self, widget):
        o = self.o
        popovers = o.visible(PICKER, o.page, timeout=0)
        if not popovers:
            fields = o.visible(ENDPOINTS, widget)
            if not fields:
                raise ToolError("The date range has no editable endpoint.", o.diagnose())
            field = fields[0].get_attribute("data-field")
            o._click_target(self._date_range_input(widget, field))
            popovers = o.visible(PICKER, o.page)
        if len(popovers) != 1:
            raise ToolError("Expected one active date range picker.", o.diagnose())
        return popovers[0]

    def set_date_range(self, name, start, end):
        """Set the start and end together using the profile's local date format."""
        o = self.o
        widget = self._date_range_widget(name, editable=True)
        with_time = self._type(name) == "datetime"
        try:
            start, end = (o.data.parse_date(value, with_time) for value in (start, end))
        except (TypeError, ValueError) as exc:
            raise ToolError("Supply a valid start and end for the date range.", o.diagnose()) from exc
        if end < start:
            raise ToolError("The end of a date range must be on or after its start.")
        formatted = tuple(o.data.format_date(value, with_time) for value in (start, end))
        if self._date_range_values(widget) == formatted:
            return

        def fields():
            return [node.get_attribute("data-field") for node in o.visible(ENDPOINTS, widget, timeout=0)]

        endpoints = fields()
        if len(endpoints) == 1:
            picker = self._date_range_picker(widget)
            toggle = o.visible("button.o_toggle_range:not(.active)", picker, timeout=0)
            if len(toggle) != 1:
                raise ToolError("The picker cannot expose its second endpoint.", o.diagnose())
            o._click_target(toggle[0])
            o.settle()
            endpoints = fields()
        if len(endpoints) != 2 or endpoints[0] == endpoints[1] or not all(endpoints):
            raise ToolError("The date range needs two distinct editable endpoints.", o.diagnose())

        o.shot(f"Set date range {name}", [widget])
        for field, value in zip(endpoints, formatted):
            editor = self._date_range_input(widget, field)
            editor.fill(value, timeout=3000)
        editor.press("Enter", timeout=3000)
        o.settle()
        if self._date_range_values(widget) != formatted:
            raise ToolError(f"The date range {name!r} did not accept both endpoints.", o.diagnose())

    def clear_date_range(self, name):
        """Clear both endpoints with Odoo's native date picker control."""
        o = self.o
        widget = self._date_range_widget(name, editable=True)
        if not any(self._date_range_values(widget)):
            return
        picker = self._date_range_picker(widget)
        clear = o.visible(".o_datetime_buttons .btn-secondary", picker, timeout=0)
        if len(clear) != 1:
            raise ToolError("The date range picker has no unique Clear button.", o.diagnose())
        o.shot(f"Clear date range {name}", clear)
        o._click_target(clear[0])
        o.settle()
        if any(self._date_range_values(widget)):
            raise ToolError(f"The date range {name!r} did not clear both endpoints.", o.diagnose())
