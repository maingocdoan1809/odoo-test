"""Edit one row in Odoo's main editable list."""
import re
from contextlib import contextmanager

from .errors import ToolError, norm
from .js import CELL_VALUE, LIST_RECORDS, MODAL, TOP_LEVEL

LIST = f".o_list_view{TOP_LEVEL}"
EDITED = f"{LIST_RECORDS}.o_selected_row"
BULK_DIALOG = f"{MODAL}:has(.o_modal_changes)"
_FIELD = re.compile(r"[A-Za-z_]\w*")


class InlineList:
    def _inline_root(self):
        o = self.o
        views = o.visible(LIST, o.scope(), timeout=0)
        if len(views) != 1 or o.scope() is not o.page:
            raise ToolError("Inline editing requires one main list outside a dialog.", o.diagnose())
        return views[0]

    def _inline_rows(self):
        return self.o.visible(EDITED, self.o.page, timeout=0)

    def _inline_idle(self):
        root = self._inline_root()
        if self._inline_rows():
            raise ToolError("Save or discard the active list row before starting another.", self.o.diagnose())
        return root

    def _find_list_row(self, text):
        from playwright.sync_api import TimeoutError as BrowserTimeout

        o = self.o
        wanted = norm(text)
        if not wanted:
            raise ToolError("Provide distinctive text for the list row.", o.diagnose())
        pattern = re.compile(r"\s+".join(re.escape(word) for word in wanted.split()), re.I)
        rows = o.scope().locator(f"{LIST_RECORDS}:visible").filter(has_text=pattern)
        try:
            rows.first.wait_for(timeout=2500)
        except BrowserTimeout:
            raise ToolError(f"No visible list row contains {text!r}.", o.diagnose()) from None
        count = rows.count()
        if count != 1:
            raise ToolError(f"Expected one visible list row for {text!r}, found {count}.", o.diagnose())
        return rows.first

    def _inline_cell(self, row, field):
        o = self.o
        if not _FIELD.fullmatch(field):
            raise ToolError(f"Invalid technical column name {field!r}.", o.diagnose())
        cells = o.visible(f'td.o_data_cell[name="{field}"]', row, timeout=0)
        if len(cells) != 1:
            raise ToolError(f"Expected one visible cell for {field!r}, found {len(cells)}.", o.diagnose())
        return cells[0]

    def inline_new(self):
        """Press New and wait for the native row editor."""
        root = self._inline_idle()
        o = self.o
        button = self._inline_control(".o_list_button_add", root, "New")
        self._start_inline(button, "New inline list row")

    def inline_edit(self, text, *, column):
        """Enter edition on a uniquely identified row through an editable column."""
        self._inline_idle()
        cell = self._inline_cell(self._find_list_row(text), column)
        if set((cell.get_attribute("class") or "").split()) & {"o_readonly_modifier", "o_list_button"}:
            raise ToolError(f"Column {column!r} does not provide an editable cell.", self.o.diagnose())
        self._start_inline(cell, f"Edit list row {text}")

    def _start_inline(self, target, caption):
        o = self.o
        o.shot(caption, [target])
        o._click_target(target)
        o.settle()
        if len(o.visible(EDITED, o.page, timeout=2)) != 1:
            raise ToolError("The list did not open an inline row editor.", o.diagnose())

    @contextmanager
    def _inline_scope(self):
        rows = self._inline_rows()
        form = self.o.form
        if len(rows) != 1 or self.o.scope() is not self.o.page:
            raise ToolError("There is no unique inline editor on the main list.", self.o.diagnose())
        previous, form.row = form.row, rows[0]
        try:
            yield
        finally:
            form.row = previous

    def inline_set(self, **values):
        """Set fields on the currently edited row using the normal form widgets."""
        with self._inline_scope():
            self.o.form.set(**values)

    def inline_value(self, field):
        """Read a live value from the currently edited row."""
        with self._inline_scope():
            return self.o.form.value(field)

    def _inline_control(self, selector, root, label):
        o = self.o
        # The control panel may be a sibling of the list renderer on older views.
        controls = o.visible(selector, root, timeout=0) or o.visible(f".o_control_panel {selector}", o.page, timeout=0)
        if len(controls) != 1 or not controls[0].is_enabled():
            raise ToolError(f"The inline list has no unique enabled {label} control.", o.diagnose())
        return controls[0]

    def _finish_inline(self, selector, label):
        o = self.o
        root = self._inline_root()
        rows = self._inline_rows()
        if len(rows) != 1:
            raise ToolError("There is no unique inline row to finish.", o.diagnose())
        button = self._inline_control(selector, root, label)
        o.shot(f"{label} inline list row", [button, rows[0]])
        o.sent = True
        o._click_target(button)
        o.settle()
        if self._inline_rows() or o.scope() is not o.page:
            o._refuse_if_error_dialog(label)
            raise ToolError(f"{label} did not close the inline editor.", o.diagnose())

    def inline_save(self):
        """Save the edited row with Odoo's list Save button."""
        self._finish_inline(".o_list_button_save", "Save")

    def inline_discard(self):
        """Cancel the edited row with Odoo's list Discard button."""
        self._finish_inline(".o_list_button_discard", "Discard")

    def bulk_edit(self, records, field, value):
        """Stage a single column change for named rows and open the native preview."""
        o = self.o
        root = self._inline_idle()
        if isinstance(records, str):
            raise ToolError("Provide a sequence of row texts for bulk editing.")
        names = [norm(text) for text in records]
        if len(names) < 2 or not all(names) or len(set(map(str.casefold, names))) != len(names):
            raise ToolError("Provide at least two different row texts for bulk editing.")
        if self.selection_count():
            raise ToolError("Clear the current list selection before staging a bulk edit.", o.diagnose())
        rows = [self._find_list_row(name) for name in names]
        identifiers = [row.get_attribute("data-id") for row in rows]
        if None in identifiers or len(set(identifiers)) != len(rows):
            raise ToolError("The supplied texts must identify separate list rows.", o.diagnose())
        self._inline_cell(rows[0], field)
        for row in rows:
            self._select(".o_list_record_selector input[type=checkbox]", row, True)
        if self.selection_count() != len(rows):
            raise ToolError("The list selection changed while staging the bulk edit.", o.diagnose())
        self.inline_edit(names[0], column=field)
        self.inline_set(**{field: value})
        if not o.visible(BULK_DIALOG, o.page, timeout=0.5):
            save = self._inline_control(".o_list_button_save", root, "Save")
            o.shot(f"Preview bulk edit of {field}", [save])
            o._click_target(save)
        self._bulk_dialog()

    def _bulk_dialog(self):
        o = self.o
        dialogs = o.visible(BULK_DIALOG, o.page, timeout=2)
        if len(dialogs) != 1:
            raise ToolError("There is no unique bulk edit preview. Check that the change differs from the original value.",
                            o.diagnose())
        return dialogs[0]

    def bulk_preview(self):
        """Read the proposed changes from the native confirmation dialog."""
        return norm(self._bulk_dialog().inner_text())

    def bulk_finish(self, *, accepted):
        """Apply or cancel a staged bulk edit."""
        if type(accepted) is not bool:
            raise ToolError("Pass accepted=True or accepted=False to finish a bulk edit.")
        o = self.o
        dialog = self._bulk_dialog()
        selector = ".modal-footer button.btn-primary" if accepted else ".modal-footer button.btn-secondary"
        buttons = o.visible(selector, dialog, timeout=0)
        if len(buttons) != 1 or not buttons[0].is_enabled():
            raise ToolError("The bulk edit preview has no unique enabled confirmation control.", o.diagnose())
        o.shot("Apply bulk edit" if accepted else "Cancel bulk edit", buttons)
        o._click_target(buttons[0])
        dialog.wait_for(state="hidden", timeout=5000)
        o.settle()

    def _list_values(self, text, fields):
        row = self._find_list_row(text)
        cells = {field: self._inline_cell(row, field) for field in fields}
        return {field: norm(cell.evaluate(CELL_VALUE)) for field, cell in cells.items()}, list(cells.values())
