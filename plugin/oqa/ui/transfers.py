"""Import preview and export configuration through Odoo's standard UI."""
import re

from .downloads import capture_download
from .errors import ToolError, norm
from .js import IMPORT_PREVIEW

IMPORT_COLUMN = ".o_import_file_column_cell > .fw-bold"
EXPORT = ".o_export_data_dialog"
EXPORT_ROWS = ".o_right_field_panel .o_export_field"


def _one(o, selector, root, description, *, timeout=1):
    items = o.visible(selector, root, timeout=timeout)
    if len(items) != 1:
        raise ToolError(f"Expected one {description}, found {len(items)}.", o.diagnose())
    return items[0]


class ImportMapping:
    def _import_preview(self):
        return _one(self.o, IMPORT_PREVIEW, self.o.page, "import preview")

    def _import_rows(self):
        return self.o.visible(f"tbody tr:has({IMPORT_COLUMN})", self._import_preview(), timeout=0)

    def _import_column(self, column):
        o = self.o
        rows = self._import_rows()
        if type(column) is int and 0 <= column < len(rows):
            return rows[column]
        matches = [row for row in rows if norm(row.locator(IMPORT_COLUMN).inner_text()) == norm(column)]
        if len(matches) != 1:
            raise ToolError(f"Found {len(matches)} import columns for {column!r}.", o.diagnose())
        return matches[0]

    def import_columns(self):
        """Read visible file headers, mapped Odoo labels, and first sample values in order."""
        return [row.evaluate("""row => ({
            column: row.querySelector('.o_import_file_column_cell > .fw-bold').innerText.trim(),
            field: row.querySelector('.o_select_menu_toggler_slot .ps-5')?.innerText.trim() || null,
            sample: row.querySelector('.o_import_preview')?.innerText.trim() || ''
        })""") for row in self._import_rows()]

    def import_map(self, column, field):
        """Map a file header or zero-based column index to a visible Odoo field label."""
        o = self.o
        row = self._import_column(column)
        toggle = _one(o, ".o_select_menu_toggler", row, "import mapping control")
        if field is None:
            clear = o.visible(".o_select_menu_toggler_clear", toggle, timeout=0)
            if clear:
                o._click_target(clear[0])
                o.settle()
            return
        selected = o.visible(".o_select_menu_toggler_slot .ps-5", toggle, timeout=0)
        if selected and norm(selected[0].inner_text()) == norm(field):
            return
        if toggle.get_attribute("aria-expanded") != "true":
            o._click_target(toggle)
        menu_id = row.locator(".o_select_menu").get_attribute("data-id")
        if not str(menu_id).isdecimal():
            raise ToolError(f"Import column {column!r} has no identifiable menu.", o.diagnose())
        menu = _one(o, f'.o_select_menu_menu:has(.o_select_menu_searchbox[data-id="{menu_id}"])',
                    o.page, "import field menu")
        search = _one(o, "input", menu, "import field search")
        search.fill(str(field), timeout=3000)
        from playwright.sync_api import TimeoutError as BrowserTimeout

        option_set = menu.locator(".o_select_menu_item:visible").filter(
            has_text=re.compile(r"^\s*" + r"\s+".join(map(re.escape, norm(field).split())) + r"\s*$"))
        try:
            option_set.first.wait_for(timeout=3000)
        except BrowserTimeout:
            available = menu.locator(".o_select_menu_item:visible").all_inner_texts()
            raise ToolError(f"No import field {field!r} for {column!r}. Visible choices: {available[:15]}.",
                            o.diagnose()) from None
        options = option_set.all()
        if len(options) != 1:
            raise ToolError(f"Found {len(options)} import fields labeled {field!r} for {column!r}.", o.diagnose())
        o.shot(f"Map import column {column} to {field}", [row, options[0]])
        o._click_target(options[0])
        o.settle()
        current = self._import_column(column).locator(".o_select_menu_toggler_slot .ps-5:visible")
        if current.count() != 1 or norm(current.inner_text()) != norm(field):
            raise ToolError(f"Import column {column!r} did not map to {field!r}.", o.diagnose())

    def _import_feedback(self, column):
        o = self.o
        if column is None:
            return o.visible(".alert", self._import_preview(), timeout=0)
        return o.visible("td:last-child .alert, td:last-child [role=alert]", self._import_column(column), timeout=0)

    def import_feedback(self, *, column=None):
        """Read visible preview/validation messages for the import or a specific file column."""
        return [norm(message.inner_text()) for message in self._import_feedback(column)]

    def import_errors(self, column):
        """Read an import column's reported line errors in their displayed order."""
        o = self.o
        row = self._import_column(column)
        more = o.visible(".o_import_report_count:has(.fa-chevron-down)", row, timeout=0)
        if len(more) == 1:
            o._click_target(more[0])
            o.settle()
        errors = o.visible(".o_import_report li.o_import_report_more, .o_import_report > p.alert-danger",
                           row, timeout=0)
        return [norm(error.inner_text()) for error in errors]


class ExportConfiguration:
    def _export_root(self):
        return _one(self.o, f".modal:not(.o_inactive_modal) {EXPORT}", self.o.page, "export dialog body")

    def export_columns(self):
        """Read the technical field paths in export order."""
        o = self.o
        return [row.get_attribute("data-field_id") for row in o.visible(EXPORT_ROWS, self._export_root(), timeout=0)]

    def _available_export(self, root, field):
        o = self.o
        parts = field.split("/")
        for index in range(1, len(parts)):
            parent = "/".join(parts[:index])
            item = _one(o, f'.o_left_field_panel [data-field_id="{parent}"]', root, f"export field {parent!r}")
            collapsed = o.visible(":scope > .o_tree_column .o_expand_parent.oi-chevron-right", item, timeout=0)
            if collapsed:
                o._click_target(collapsed[0])
                o.settle()
        return _one(o, f'.o_left_field_panel [data-field_id="{field}"]', root, f"export field {field!r}")

    def export_configure(self, fields, *, format="xlsx"):
        """Choose exactly these export fields in order and select the file format."""
        fields = list(fields)
        if not fields or len(set(fields)) != len(fields) or any(not re.fullmatch(r"[\w.]+(?:/[\w.]+)*", f) for f in fields):
            raise ToolError("Provide distinct export field paths in the requested order.")
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", format):
            raise ToolError("Invalid export format.")
        o = self.o
        root = self._export_root()
        radio = _one(o, f'.o_export_format input[value="{format}"]', root, f"export format {format!r}")
        radio.set_checked(True, timeout=3000)
        existing = self.export_columns()
        if existing != fields:
            available = [self._available_export(root, field) for field in fields]
            for field in existing:
                remove = _one(o, f'{EXPORT_ROWS}[data-field_id="{field}"] .o_remove_field', root, f"Remove export field {field!r}")
                o._click_target(remove)
            for field, item in zip(fields, available):
                add = _one(o, ":scope > .o_tree_column .o_add_field:not(.o_inactive)", item, f"Add export field {field!r}")
                o._click_target(add)
            if self.export_columns() != fields:
                raise ToolError("The export dialog does not show the requested field order.", o.diagnose())

    def export_download(self):
        """Download the file configured in the active export dialog."""
        o = self.o
        self._export_root()
        button = _one(o, ".modal-footer .o_select_button:enabled", o.scope(), "enabled Export button")
        return capture_download(o, button, "Download configured export")
