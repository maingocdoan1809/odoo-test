"""One2many / many2many tables inside a form (order lines, placeholders...). The row being edited is the scope of Form.set."""
from .session import ToolError, norm
from .js import ROW_CELLS

ADD = ".o_field_x2many_list_row_add > a"
ROWS = ".o_data_row:visible"


def row_values(table):
    return table.locator(ROWS).evaluate_all(ROW_CELLS)


class Lines:
    def __init__(self, form):
        self.form = form

    def _field(self, field):
        found = self.form.o.visible(f".o_field_widget[name='{field}']", self.form.o.scope())
        if not found:
            raise ToolError(f"Table {field!r} is not visible on this screen.{self.form._why(field, 'invisible')}", self.form.o.diagnose())
        return found[0]

    def add(self, field, *, replace_tags=None, **values):
        """Add a regular row to table `field` and fill its cells by technical name, in order."""
        o = self.form.o
        table = self._field(field)
        self._show_optional(table, values.keys() | (replace_tags or {}).keys())
        links = o.visible(ADD, table)
        if not links:
            raise ToolError(f"Table {field!r} has no add-a-line link: it is read-only now or only opens a dialog.{self.form._why(field, 'readonly')}", o.diagnose())
        # Odoo renders regular line creation first, followed by section/note variants.
        o.shot(f"Add a line to {field}", links[:1])
        links[0].click(timeout=3000)
        o.settle()
        return self._fill(field, table.locator(".o_selected_row:visible"), values, replace_tags)

    def set(self, field, *, row=None, replace_tags=None, **values):
        """Edit an existing row by its visible index, or the only visible row."""
        o, table = self.form.o, self._field(field)
        self._show_optional(table, values.keys() | (replace_tags or {}).keys())
        rows, selected = table.locator(ROWS), table.locator(".o_selected_row:visible")
        count = rows.count()
        if (row is None and count != 1) or (row is not None and not 0 <= row < count):
            raise ToolError(f"Table {field!r} has {count} visible rows; specify one valid row to edit.", o.diagnose())
        target = rows.nth(0 if row is None else row)
        if not target.and_(selected).count():
            name = next(iter(values or replace_tags or {}), None)
            cell = target.locator(f"td[name='{name}']:visible")
            if cell.count() != 1:
                raise ToolError(f"Table {field!r} has no unique visible cell for {name!r}.", o.diagnose())
            o._click_target(cell)
            o.settle()
        return self._fill(field, target.and_(selected), values, replace_tags)

    def _show_optional(self, table, names):
        o = self.form.o
        missing = [name for name in names if not table.locator(f"th[data-name='{name}']:visible").count()]
        toggle = table.locator(".o_optional_columns_dropdown button:visible")
        if missing and toggle.count() == 1:
            o._click_target(toggle)
            try:
                for name in missing:
                    boxes = o.visible(f":is(.o-dropdown--menu, .dropdown-menu) input[name='{name}']", o.page, timeout=0)
                    if len(boxes) == 1 and not boxes[0].is_checked():
                        o._click_target(boxes[0])
            finally:
                o.page.keyboard.press("Escape")

    def _fill(self, field, row, values, replace_tags):
        o = self.form.o
        try:
            row.first.wait_for(state="visible", timeout=3000)
        except Exception as e:
            raise ToolError(f"No row opened for editing in table {field!r}.", o.diagnose()) from e
        self.form.row = row.first
        try:
            self.form.set(**values)
            for name, choices in (replace_tags or {}).items():
                self._replace_tags(name, choices)
        finally:
            self.form.row = None
        return self

    def _replace_tags(self, name, choices):
        """Replace tags after the other line fields have applied their defaults."""
        o = self.form.o
        widget = self.form.widget(name)
        tags = widget.locator(".o_tag:visible, .badge:visible")
        remove = tags.locator(".o_delete:visible")
        existing = tags.count()
        for _ in range(existing):
            if not remove.count():
                raise ToolError(f"Cannot remove a tag from {name!r}.", o.diagnose())
            remove.first.click(timeout=3000)
            o.settle()
        if tags.count():
            raise ToolError(f"Could not clear all the tags from {name!r}.", o.diagnose())
        self.form.set(**{name: choices})

    def rows(self, field):
        """Visible rows of table `field` as lists of cell texts (for checks)."""
        table = self._field(field)
        return [[norm(cell) for cell in row] for row in row_values(table)]

    def count(self, field):
        return len(self.rows(field))

    def remove(self, field, row_text):
        table = self._field(field)
        row = [r for r in table.locator(ROWS).all() if norm(row_text) in norm(r.inner_text())]
        if len(row) != 1:
            raise ToolError(f"{len(row)} rows of {field!r} contain {row_text!r}; need exactly one.", self.form.o.diagnose())
        row[0].locator(".o_list_record_remove button, .o_list_record_remove").first.click()
        self.form.o.settle()
