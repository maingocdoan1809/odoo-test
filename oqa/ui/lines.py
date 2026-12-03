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

    def _relation(self, field):
        spec = self.form.o._form_meta() or {}
        return next((f.get("relation") for f in spec.get("fields", []) if f["name"] == field), None)

    def add(self, field, *, replace_tags=None, **values):
        """Add an x2many record through its rendered list or kanban subview."""
        o = self.form.o
        table = self._field(field)
        if self._kind(table) == "kanban":
            return self._add_kanban(field, table, values)
        self._show_optional(table, values.keys() | (replace_tags or {}).keys())
        links = o.visible(ADD, table)
        if not links:
            raise ToolError(f"Table {field!r} has no add-a-line link: it is read-only now or only opens a dialog.{self.form._why(field, 'readonly')}", o.diagnose())
        # Odoo renders regular line creation first, followed by section/note variants.
        o.shot(f"Add a line to {field}", links[:1])
        links[0].click(timeout=3000)
        o.settle()
        return self._fill(field, table.locator(".o_selected_row:visible"), values, replace_tags)

    @staticmethod
    def _kind(widget):
        classes = widget.get_attribute("class") or ""
        classes = classes if isinstance(classes, str) else ""
        kanban_count = widget.locator(".o_kanban_view:visible").count()
        if (isinstance(kanban_count, int) and kanban_count > 0) or "o_field_x2many_kanban" in classes:
            return "kanban"
        list_count = widget.locator(".o_list_view:visible").count()
        if (isinstance(list_count, int) and list_count > 0) or "o_field_x2many_list" in classes:
            return "list"
        return "unknown"

    def _add_kanban(self, field, widget, values):
        o = self.form.o
        controls = o.visible(".o-kanban-button-new, .o_kanban_button_new, .o_kanban_record_new, button, a, [role=button]", widget, timeout=0)
        labels = {"add", "add a line", "new", "create", "add contact", "add an item", "add a record",
                  "thêm", "thêm dòng", "tạo", "新規", "追加"}
        choices = [c for c in controls if c.get_attribute("class") and
                   any(token in c.get_attribute("class") for token in ("kanban-button-new", "kanban_record_new", "kanban_button_new"))]
        if not choices:
            choices = [c for c in controls if norm(c.inner_text() or c.get_attribute("aria-label") or c.get_attribute("title")).casefold() in labels]
        if len(choices) != 1:
            visible = [norm(c.inner_text() or c.get_attribute("aria-label") or c.get_attribute("title")) for c in controls[:15]]
            raise ToolError(f"The {field!r} x2many field uses a kanban subview, but has {len(choices)} unambiguous add controls. "
                            f"Visible controls: {visible}. Inspect the current card view and add through its on-screen control.", o.diagnose())
        o.shot(f"Add a card to {field}", choices)
        o._click_target(choices[0])
        o.settle()
        dialog = o.visible(".modal:visible .modal-content", o.page, timeout=0)
        if dialog:
            parent_model = o.model
            relation = self._relation(field)
            if relation:
                o.model = relation
            try:
                self.form.set(**values)
                saves = o.visible(".o_form_button_save", dialog[0], timeout=0)
                if len(saves) != 1:
                    saves = [b for b in o.visible("button", dialog[0], timeout=0)
                             if norm(b.inner_text() or b.get_attribute("aria-label")) in {"Save", "Save & Close", "Lưu", "保存"}]
                if len(saves) != 1:
                    raise ToolError(f"The new {field!r} card dialog has no unique Save control.", o.diagnose())
                o.shot(f"Save {field} card", saves)
                o._click_target(saves[0])
                o.settle()
                try:
                    dialog[0].wait_for(state="hidden", timeout=5000)
                except Exception as e:
                    raise ToolError(f"The new {field!r} card did not close after Save.", o.diagnose()) from e
            finally:
                o.model = parent_model
            return self
        card_form = o.visible(".o_kanban_record_new:visible, .o_kanban_record:has(input:visible), .o_kanban_record:has(.o_field_widget:visible)", widget, timeout=1)
        if len(card_form) == 1:
            parent_model = o.model
            relation = self._relation(field)
            if relation:
                o.model = relation
            self.form.row = card_form[0]
            try:
                self.form.set(**values)
                saves = o.visible(".o_form_button_save", card_form[0], timeout=0)
                if len(saves) != 1:
                    raise ToolError(f"The new {field!r} kanban card has no unique Save control.", o.diagnose())
                o.shot(f"Save {field} card", saves)
                o._click_target(saves[0])
                o.settle()
            finally:
                self.form.row = None
                o.model = parent_model
            return self
        raise ToolError(f"Adding to {field!r} opened neither a card editor nor a dialog. Inspect the visible kanban card flow.", o.diagnose())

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
        """Visible list rows as cell texts. Use cards() for an x2many kanban subview."""
        table = self._field(field)
        if self._kind(table) == "kanban":
            raise ToolError(f"{field!r} is rendered as kanban cards. Use o.form.lines.cards({field!r}) or check the parent field.", self.form.o.diagnose())
        return [[norm(cell) for cell in row] for row in row_values(table)]

    def cards(self, field):
        """Visible text from each card in an embedded kanban x2many field."""
        widget = self._field(field)
        if self._kind(widget) != "kanban":
            raise ToolError(f"{field!r} is not rendered as an embedded kanban.", self.form.o.diagnose())
        return [norm(card.inner_text()) for card in widget.locator(".o_kanban_record:visible").all()]

    def count(self, field):
        widget = self._field(field)
        return len(self.cards(field)) if self._kind(widget) == "kanban" else len(self.rows(field))

    def remove(self, field, row_text):
        table = self._field(field)
        if self._kind(table) == "kanban":
            raise ToolError(f"{field!r} is rendered as kanban cards. Remove a card through its visible card action after inspecting it.", self.form.o.diagnose())
        row = [r for r in table.locator(ROWS).all() if norm(row_text) in norm(r.inner_text())]
        if len(row) != 1:
            raise ToolError(f"{len(row)} rows of {field!r} contain {row_text!r}; need exactly one.", self.form.o.diagnose())
        row[0].locator(".o_list_record_remove button, .o_list_record_remove").first.click()
        self.form.o.settle()
