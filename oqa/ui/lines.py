"""One2many / many2many tables inside a form (order lines, placeholders...). The row being edited is the scope of Form.set."""
from .session import ToolError, norm
from .js import ROW_CELLS

ADD = ".o_field_x2many_list_row_add > a"
ROWS = ".o_data_row:visible"
# The "Add ..." control and the spacing ghosts are also .o_kanban_record in Odoo 19: they are not data cards.
CARDS = ".o_kanban_record:not(.o-kanban-button-new):not(.o_kanban_ghost):visible"
SAVE_LABELS = {"Save", "Save & Close", "Lưu", "保存"}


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
        relation = next((f.get("relation") for f in spec.get("fields", []) if f["name"] == field), None)
        if relation:
            return relation
        try:
            return self.form.o.rpc.fields(self.form.o.model).get(field, {}).get("relation")
        except Exception:
            return None

    def add(self, field, *, replace_tags=None, **values):
        """Add an x2many record through its rendered list or kanban subview."""
        o = self.form.o
        table = self._field(field)
        if self._kind(table) == "kanban":
            return self._add_kanban(field, table, values, replace_tags)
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

        def shown(selector):
            count = widget.locator(selector).count()
            return count if isinstance(count, int) else 0
        if "o_field_x2many_kanban" in classes or shown(".o_kanban_view:visible"):
            return "kanban"
        if "o_field_x2many_list" in classes or shown(".o_list_view:visible"):
            return "list"
        return "unknown"

    def _add_kanban(self, field, widget, values, replace_tags=None):
        o = self.form.o
        choices = self._kanban_add_controls(field, widget)
        o.shot(f"Add a card to {field}", choices)
        o._click_target(choices[0])
        o.settle()
        dialogs = o.visible(".modal:visible .modal-content", o.page, timeout=0)
        if not dialogs:
            raise ToolError(f"Adding to {field!r} opened no card dialog. This kanban card view has no inline editor: "
                            f"inspect the visible Add control and the screen it opens.", o.diagnose())
        return self._fill_kanban_dialog(field, dialogs, values, replace_tags)

    def _kanban_add_controls(self, field, widget):
        o = self.form.o
        controls = o.visible(".o-kanban-button-new, .o_kanban_button_new, .o_kanban_record_new, button, a, [role=button]", widget, timeout=0)
        labels = {"add", "add a line", "new", "create", "add contact", "add an item", "add a record",
                  "thêm", "thêm dòng", "tạo", "新規", "追加"}
        def classes(control):
            value = control.get_attribute("class") or ""
            return value if isinstance(value, str) else ""
        choices = [c for c in controls if any(token in classes(c) for token in
                                              ("kanban-button-new", "kanban_record_new", "kanban_button_new"))]
        if not choices:
            choices = [c for c in controls if norm(c.inner_text() or c.get_attribute("aria-label") or c.get_attribute("title")).casefold() in labels]
        if len(choices) != 1:
            visible = [norm(c.inner_text() or c.get_attribute("aria-label") or c.get_attribute("title")) for c in controls[:15]]
            raise ToolError(f"The {field!r} x2many field uses a kanban subview, but has {len(choices)} unambiguous add controls. "
                            f"Visible controls: {visible}. Inspect the current card view and add through its on-screen control.", o.diagnose())
        return choices

    def _fill_kanban_dialog(self, field, dialogs, values, replace_tags):
        """Fill the dialog a kanban Add opened: a record form (one2many) or a select-then-create dialog (many2many)."""
        o = self.form.o
        create = o.visible(".o_create_button:visible", dialogs[-1], timeout=0)
        if create:
            if not values and not replace_tags:
                raise ToolError(f"Adding to the many2many {field!r} asks for a new record: pass its field values to "
                                f"o.form.lines.add({field!r}, ...).", o.diagnose())
            o.shot(f"Create a new {field} record", create)
            o._click_target(create[0])
            o.settle()
            dialogs = o.visible(".modal:visible .modal-content", o.page, timeout=2)
            if len(dialogs) < 2:
                raise ToolError(f"The New button of the {field!r} add dialog did not open a form to fill.", o.diagnose())
        dialog = dialogs[-1]
        parent_model = o.model
        relation = self._relation(field)
        if relation:
            o.model = relation
        try:
            self.form.set(**values)
            for name, choices in (replace_tags or {}).items():
                self._replace_tags(name, choices)
            saves = o.visible(".o_form_button_save", dialog, timeout=0)
            if len(saves) != 1:
                saves = [b for b in o.visible("button", dialog, timeout=0)
                         if norm(b.inner_text() or b.get_attribute("aria-label")) in SAVE_LABELS]
            if len(saves) != 1:
                raise ToolError(f"The new {field!r} card dialog has no unique Save control.", o.diagnose())
            o.shot(f"Save {field} card", saves)
            o._click_target(saves[0])
            o.settle()
            try:
                dialog.wait_for(state="hidden", timeout=5000)
            except Exception as e:
                raise ToolError(f"The new {field!r} card did not close after Save.", o.diagnose()) from e
            select = o.visible(".modal:visible .o_select_button:visible", o.page, timeout=0)
            if select:
                o.shot(f"Select the new {field} record", select)
                o._click_target(select[0])
                o.settle()
        finally:
            o.model = parent_model
        return self

    def set(self, field, *, row=None, replace_tags=None, **values):
        """Edit an existing row by its visible index, or the only visible row."""
        o, table = self.form.o, self._field(field)
        if self._kind(table) == "kanban":
            raise ToolError(f"{field!r} is rendered as kanban cards, not as inline rows: open a card on the live page and edit it "
                            f"there, then check it with o.form.lines.cards({field!r}).", o.diagnose())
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
        return [norm(card.inner_text()) for card in widget.locator(CARDS).all()]

    def count(self, field):
        widget = self._field(field)
        return len(self.cards(field)) if self._kind(widget) == "kanban" else len(self.rows(field))

    def remove(self, field, row_text):
        table = self._field(field)
        if self._kind(table) == "kanban":
            raise ToolError(f"{field!r} is rendered as kanban cards: remove one through the card's own dropdown menu "
                            f"(open it on the live page) or unlink it on the parent form.", self.form.o.diagnose())
        row = [r for r in table.locator(ROWS).all() if norm(row_text) in norm(r.inner_text())]
        if len(row) != 1:
            raise ToolError(f"{len(row)} rows of {field!r} contain {row_text!r}; need exactly one.", self.form.o.diagnose())
        row[0].locator(".o_list_record_remove button, .o_list_record_remove").first.click()
        self.form.o.settle()
