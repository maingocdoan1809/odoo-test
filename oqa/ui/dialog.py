"""Controls scoped to the top Odoo dialog."""
from .controls import DIALOG_SECTIONS, matches_label
from .errors import ToolError, norm
from .transfers import ExportConfiguration

MODAL = ".modal:not(.o_inactive_modal) .modal-content"


class Dialog(ExportConfiguration):
    def __init__(self, o):
        self.o = o

    def _root(self):
        dialogs = self.o.visible(MODAL, self.o.page)
        if not dialogs:
            raise ToolError("No active dialog is visible.", self.o.diagnose())
        return dialogs[-1]

    def text(self):
        """Read the text of the active dialog."""
        return norm(self._root().inner_text())

    def confirm(self, accepted=True):
        """Accept or decline a confirmation dialog using its footer controls."""
        self.o._answer_dialog(accepted)

    def _record_list(self):
        selectors = self.o.visible(f"{MODAL}:has(.o_list_view .o_list_renderer)", self.o.page)
        if len(selectors) != 1:
            raise ToolError("No unique active record-selection dialog is visible.", self.o.diagnose())
        return selectors[0]

    def search_records(self, label, value):
        """Use the visible Search suggestion in the active record selector."""
        self.o.list._search(self._record_list(), label, value)

    def records(self):
        """Read visible rows in the active record selector."""
        return [norm(row.inner_text()) for row in self.o.visible(".o_data_row", self._record_list(), timeout=0)]

    def _consume_choice_labels(self, consume):
        """Read record labels from every picker page, leaving the parent field unchanged."""
        o = self.o
        dialog = self._record_list()
        labels = []
        previous = 0
        try:
            while True:
                rows = o.visible(".o_data_row", dialog, timeout=0)
                for row in rows:
                    cells = o.visible("td[name=display_name]", row, timeout=0)
                    cells = cells or o.visible("td[name=name]", row, timeout=0)
                    cells = cells or o.visible("td.o_data_cell", row, timeout=0)
                    if len(cells) != 1:
                        raise ToolError("The record picker does not expose a unique name column.", o.diagnose())
                    labels.append(norm(cells[0].inner_text()))

                if not o.visible(".o_pager", dialog, timeout=0):
                    break
                _, last, total = self.page_range(exact=True)
                if last == total:
                    break
                if last <= previous:
                    raise ToolError("The record picker did not advance to the next page.", o.diagnose())
                previous = last
                o.shot(f"Available field choices through row {last} of {total}", rows[:5])
                self.page("next")
            return consume(labels, rows[:5] or [dialog])
        finally:
            close = o.visible(".modal-header .btn-close", dialog, timeout=0)
            if len(close) == 1:
                o._click_target(close[0])
            else:
                o.page.keyboard.press("Escape")
            dialog.wait_for(state="hidden", timeout=3000)

    def _record_pager(self):
        return self.o.list._pager(self._record_list())

    def page_range(self, *, exact=False):
        """Read the visible range of the active record picker."""
        return self.o.list._read_page(self._record_pager(), exact)

    def page(self, direction):
        """Move between pages of the active record picker."""
        self.o.list._move_page(self._record_pager(), direction)

    def page_to(self, first, last=None):
        """Enter an inclusive range in the active record picker."""
        return self.o.list._jump_page(self._record_pager(), first, last)

    def choose_records(self, texts):
        """Check several unique visible rows in a multi-record selector and confirm."""
        o = self.o
        dialog = self._record_list()
        texts = [norm(text).casefold() for text in texts]
        if not texts or "" in texts:
            raise ToolError("Provide one or more distinctive record texts.", o.diagnose())
        if len(o.visible(".o_select_button", dialog, timeout=0)) != 1:
            raise ToolError("The active dialog does not offer multi-record selection.", o.diagnose())
        rows = o.visible(".o_data_row", dialog)
        labels = [norm(row.inner_text()).casefold() for row in rows]
        indexes = []
        for text in texts:
            hits = [index for index, label in enumerate(labels) if text in label]
            if len(hits) != 1 or hits[0] in indexes:
                raise ToolError(f"Selection {text!r} does not identify a distinct dialog row.", o.diagnose())
            indexes.append(hits[0])
        for index in indexes:
            o.list._select(".o_list_record_selector input[type=checkbox]", rows[index], True)
        self._confirm_records(dialog)

    def _confirm_records(self, dialog):
        o = self.o
        buttons = o.visible(".o_select_button:enabled", dialog, timeout=2)
        if len(buttons) != 1:
            raise ToolError("Selecting the records did not enable a unique Select button.", o.diagnose())
        o.shot("Confirm selected records", buttons)
        active = dialog.element_handle()
        o._click_target(buttons[0])
        active.wait_for_element_state("hidden", timeout=3000)
        o.settle()

    def choose_record(self, text):
        """Select the unique matching row in a single-record selector."""
        o = self.o
        dialog = self._record_list()
        if o.visible(".o_select_button", dialog, timeout=0):
            raise ToolError("This dialog requires multi-record selection.", o.diagnose())
        rows = [row for row in o.visible(".o_data_row", dialog)
                if norm(text) and norm(text).casefold() in norm(row.inner_text()).casefold()]
        if len(rows) != 1:
            raise ToolError(f"Found {len(rows)} dialog records matching {text!r}.", o.diagnose())
        cells = o.visible("td.o_data_cell:not(:has(a, button, input, select, textarea, [role=button]))", rows[0], timeout=0)
        if not cells:
            raise ToolError(f"Record {text!r} has no safe selection cell.", o.diagnose())
        o.shot(f"Select record {text}", [rows[0]])
        active = dialog.element_handle()
        o._click_target(cells[0])
        active.wait_for_element_state("hidden", timeout=3000)
        o.settle()

    def click(self, label, *, section=None):
        """Click by exact label in the active dialog, optionally within header, body, or footer."""
        o = self.o
        selector = "button"
        if section is not None:
            if section not in DIALOG_SECTIONS:
                raise ToolError(f"Unknown dialog section {section!r}.", o.diagnose())
            selector = f"{DIALOG_SECTIONS[section]} button"
        buttons = [button for button in o.visible(selector, self._root())
                   if matches_label(button, norm(label).casefold()) and button.is_enabled()
                   and button.get_attribute("aria-disabled") != "true"]
        if len(buttons) != 1:
            hint = " Specify section='header', 'body' or 'footer'." if len(buttons) > 1 and section is None else ""
            raise ToolError(f"No unique enabled button {label!r} in the active dialog.{hint}", o.diagnose())
        o.shot(f"Dialog: {label}", buttons)
        o._click_target(buttons[0])
        o.settle()
