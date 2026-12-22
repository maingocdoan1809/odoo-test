"""Selection state and toolbar controls of Odoo's main record views."""
import re

from .errors import ToolError, norm
from .js import LIST_RECORDS, TOP_LEVEL

HEADER = f".o_list_view{TOP_LEVEL} thead .o_list_record_selector input[type=checkbox]{TOP_LEVEL}"
MATCHING = ".o_control_panel .o_select_domain"
CLEAR = ".o_control_panel .o_unselect_all"
KANBAN_IDLE = f".o_kanban_view.o_kanban_selection_available{TOP_LEVEL}"


class ListSelection:
    def select_all(self, *, selected=True, matching=False):
        """Set the page selection, or select all records matching the current search."""
        o = self.o
        root = o.scope()
        if not selected and matching:
            buttons = o.visible(CLEAR, root, timeout=0)
            if len(buttons) == 1:
                o._click_target(buttons[0])
                o.settle()
                return
        self._select(HEADER, root, selected)
        if matching and selected:
            buttons = o.visible(MATCHING, root, timeout=0)
            if len(buttons) == 1:
                o.shot("Select all records matching the search", buttons)
                o._click_target(buttons[0])
                o.settle()
            elif len(buttons) > 1:
                raise ToolError("Found multiple controls to select all matching records.", o.diagnose())
            if self.selection_count() != self.page_range(exact=True)[2]:
                raise ToolError("The selection does not cover every matching record.", o.diagnose())

    def selection_count(self):
        """Read the selected record count displayed in the list or Kanban toolbar."""
        o = self.o
        root = o.scope()
        buttons = o.visible(CLEAR, root, timeout=0)
        if not buttons:
            if o.visible(KANBAN_IDLE, root, timeout=0):
                return 0
            headers = o.visible(HEADER, root, timeout=0)
            if len(headers) == 1 and not headers[0].evaluate("el => el.checked || el.indeterminate"):
                return 0
            raise ToolError("The records toolbar does not show a readable selection count.", o.diagnose())
        if len(buttons) == 1:
            counts = buttons[0].locator("xpath=..").locator("b:visible").all_inner_texts()
            if len(counts) == 1 and (digits := re.sub(r"\D", "", counts[0])):
                return int(digits)
        raise ToolError("The records toolbar does not show a unique selection count.", o.diagnose())

    def clear_selection(self):
        """Clear the current list or Kanban selection through its toolbar."""
        if self.selection_count() == 0:
            return
        o = self.o
        button = self._view_one(CLEAR, "Unselect All button")
        o.shot("Clear record selection", [button])
        o._click_target(button)
        o.settle()
        if self.selection_count() != 0:
            raise ToolError("The records toolbar still shows a selection.", o.diagnose())

    def select_row(self, text, *, selected=True):
        o = self.o
        rows = [r for r in o.visible(LIST_RECORDS, o.scope()) if norm(text).casefold() in norm(r.inner_text()).casefold()]
        if not rows and o.visible(f".o_kanban_view{TOP_LEVEL}", o.scope(), timeout=0):
            if o.visible(KANBAN_IDLE, o.scope(), timeout=0):
                return self.kanban_select(text, selected=selected)
            if o.visible(".o_cp_switch_buttons button.o_list", o.page, timeout=0):
                self.switch("list")
                rows = [r for r in o.visible(LIST_RECORDS, o.scope()) if norm(text).casefold() in norm(r.inner_text()).casefold()]
        if len(rows) != 1:
            raise ToolError(f"{len(rows)} rows contain {text!r} (need one).", o.diagnose())
        self._select(".o_list_record_selector input[type=checkbox]", rows[0], selected)

    def click_in_row(self, text, label):
        """Press the button named `label` in the one list row that contains `text`."""
        o = self.o
        rows = [r for r in o.visible(LIST_RECORDS, o.scope()) if norm(text).casefold() in norm(r.inner_text()).casefold()]
        if len(rows) != 1:
            raise ToolError(f"{len(rows)} rows contain {text!r} (need one).", o.diagnose())
        # The text, not the accessible name: an icon in the button adds its own character to that name.
        buttons = [b for b in o.visible("button, a[role=button]", rows[0], timeout=0) if norm(label) in (norm(b.inner_text()), b.get_attribute("title"))]
        if len(buttons) != 1:
            raise ToolError(f"The row containing {text!r} has {len(buttons)} buttons named {label!r}.", o.diagnose())
        o.shot(f"Click {label} in {text}", buttons)
        o._click_target(buttons[0])
        o.settle()

    def _select(self, selector, root, selected):
        o = self.o
        boxes = o.visible(selector, root, timeout=0)
        if len(boxes) != 1:
            raise ToolError("There is no unique record-selection checkbox in the requested scope.", o.diagnose())
        boxes[0].set_checked(selected, timeout=3000)
        o.settle()
