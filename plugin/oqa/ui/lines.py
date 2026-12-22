"""One2many / many2many tables inside a form (order lines, placeholders...). The row being edited is the scope of Form.set."""
from .session import ToolError, norm
from .js import CELL_VALUE, KANBAN_CARDS, LIST_ROWS, MODAL, ROW_CELLS
from .controls import matches_label
from .embedded_controls import LINE_DESCRIPTION, EmbeddedControls
from .errors import ExpectFailed, NoMatch, _num

from . import vocab

ADD = vocab.selector("add_line")      # default; call sites read vocab again so a workspace override applies
ROWS = f"{LIST_ROWS}:visible"
CARDS = f"{KANBAN_CARDS}:visible"
CARD_FORM = f"{MODAL}:is(.o_form_view, :has(.o_form_view))"


def row_values(table):
    return table.locator(ROWS).evaluate_all(ROW_CELLS)


class Lines(EmbeddedControls):
    def __init__(self, form):
        self.form = form

    def _field(self, field):
        found = self.form.o.visible(f".o_field_widget[name='{field}']", self.form.o.scope())
        if not found and self.form.row is None and self.form.o.notebook.reveal(field):      # the table is on a closed tab
            found = self.form.o.visible(f".o_field_widget[name='{field}']", self.form.o.scope())
        if not found:
            raise ToolError(f"Table {field!r} is not visible on this screen.{self.form._why(field, 'invisible')}", self.form.o.diagnose())
        if len(found) != 1:
            raise ToolError(f"Found {len(found)} visible versions of {field!r}. Open the intended tab or dialog.", self.form.o.diagnose())
        return found[0]

    def _relation(self, field):
        o = self.form.o
        relation = o.rpc.fields(o.model).get(field, {}).get("relation")
        if not relation:
            raise ToolError(f"No related model is available for {o.model}.{field}.", o.diagnose())
        return relation

    def add(self, field, *, replace_tags=None, control=None, **values):
        """Add an x2many record through its rendered list or kanban subview."""
        o = self.form.o
        table = self._field(field)
        if self._kind(table) == "kanban":
            if control is not None:
                raise ToolError("An explicit add control requires an embedded list.", o.diagnose())
            return self._add_kanban(field, table, values, replace_tags)
        self._show_optional(table, values.keys() | (replace_tags or {}).keys())
        links = o.visible(vocab.selector("add_line"), table)
        if control is not None:
            links = [link for link in links if matches_label(link, norm(control).casefold())]
            if len(links) != 1:
                raise ToolError(f"Table {field!r} has {len(links)} add controls labeled {control!r}.", o.diagnose())
        if not links:
            raise ToolError(f"Table {field!r} has no add-a-line link: it is read-only now or only opens a dialog.{self.form._why(field, 'readonly')}", o.diagnose())
        # Odoo renders regular line creation first, followed by section/note variants.
        o.shot(f"Add a line to {field}", links[:1])
        o.sent = True
        links[0].click(timeout=3000)
        o.settle()
        selected = table.locator(".o_selected_row:visible")
        if not selected.count():
            # The list has no inline editor: Add opened a record dialog (a list subview with its own form). Fill that dialog.
            dialogs = [f for f in o.visible(CARD_FORM, o.page, timeout=2)
                       if f.evaluate("(form, widget) => !form.contains(widget)", table.element_handle()) is True]
            if dialogs:
                return self._edit_dialog(field, dialogs[-1], self._relation(field), values, replace_tags)
        if not selected.count() and not values and not replace_tags and o.visible(".modal .o_list_renderer, .modal .o_list_view", o.page, timeout=2):
            return None          # many2many: Add opened a record selector; choose in it with dialog.choose / dialog.choose_many
        return self._fill(field, selected, values, replace_tags, new=True)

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
        relation = self._relation(field)
        choices = self._kanban_add_controls(field, widget)
        o.shot(f"Add a card to {field}", choices)
        o.sent = True
        o._click_target(choices[0])
        o.settle()
        dialogs = o.visible(".modal:visible .modal-content", o.page, timeout=0)
        if not dialogs:
            raise ToolError(f"Adding to {field!r} opened no card dialog. This kanban card view has no inline editor: "
                            f"inspect the visible Add control and the screen it opens.", o.diagnose())
        return self._fill_kanban_dialog(field, widget, dialogs[-1], relation, values, replace_tags)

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

    def _fill_kanban_dialog(self, field, widget, dialog, relation, values, replace_tags):
        """Fill the dialog a kanban Add opened: a record form (one2many) or a select-then-create dialog (many2many)."""
        o = self.form.o
        create = o.visible(".o_create_button", dialog, timeout=0)
        if len(create) > 1:
            raise ToolError(f"The {field!r} card selection dialog has no unique New control.", o.diagnose())
        if create:
            if not values and not replace_tags:
                raise ToolError(f"Adding to the many2many {field!r} asks for a new record: pass its field values to "
                                f"o.form.lines.add({field!r}, ...).", o.diagnose())
            o.shot(f"Create a new {field} record", create)
            o._click_target(create[0])
            o.settle()
        forms = o.visible(CARD_FORM, o.page, timeout=2)
        if not forms or forms[-1].evaluate("(form, addWidget) => form.contains(addWidget)", widget.element_handle()) is True:
            raise ToolError(f"The {field!r} add dialog has no record form. Inspect its selection controls.", o.diagnose())
        return self._edit_dialog(field, forms[-1], relation, values, replace_tags)

    def _edit_dialog(self, field, dialog, relation, values, replace_tags=None, *, discard=False):
        o = self.form.o
        card_dialog = dialog.element_handle()
        parent_model, parent_scope = o.model, self.form.row
        o.model, self.form.row = relation, dialog
        try:
            self.form.set(**values)
            for name, choices in (replace_tags or {}).items():
                self._replace_tags(name, choices)
            verb = "Discard" if discard else "Save"
            buttons = o.visible(".o_form_button_cancel" if discard else ".o_form_button_save", dialog, timeout=0)
            if not buttons and not discard:
                buttons = [b for b in o.visible("button", dialog, timeout=0)
                         if norm(b.inner_text() or b.get_attribute("aria-label")) in vocab.get("save_labels")]
            if len(buttons) != 1:
                raise ToolError(f"The {field!r} card dialog has no unique {verb} control.", o.diagnose())
            o.shot(f"{verb} {field} card", buttons)
            o._click_target(buttons[0])
            o.settle()
            try:
                card_dialog.wait_for_element_state("hidden", timeout=5000)
            except Exception as e:
                raise ToolError(f"The {field!r} card did not close after {verb}.", o.diagnose()) from e
        finally:
            o.model, self.form.row = parent_model, parent_scope
        return self

    def _positioned_item(self, root, selector, text):
        o = self.form.o
        key = norm(text).casefold()
        items = []
        for i, item in enumerate(o.visible(selector, root, timeout=1)):
            rendered = norm(item.inner_text()).casefold()
            if selector in {ROWS, LIST_ROWS} and key not in rendered:
                description = item.locator(f"{LINE_DESCRIPTION}:visible")
                if description.count() == 1:
                    rendered += " " + norm(description.evaluate(CELL_VALUE)).casefold()
            if key and key in rendered:
                items.append((i, item))
        if len(items) != 1:
            raise (ToolError if items else NoMatch)(f"Found {len(items)} records matching {text!r}; a unique visible match is required.", o.diagnose())
        return items[0]

    def _open_item(self, field, widget, text, *, row=None):
        o = self.form.o
        kanban = self._kind(widget) == "kanban"
        position, item = self._positioned_item(widget, CARDS if kanban else ROWS, text)
        kind = "card" if kanban else "row"
        if row is not None and (type(row) is not int or row < 0):
            raise ToolError("The embedded record position must be a nonnegative row index.")
        if row is not None and position != row:
            detail = f"{field}: {text!r} is in {kind} {position + 1}, expected {kind} {row + 1}"
            o.shot(detail, [item], ok=False)
            raise ExpectFailed(detail, row + 1, position + 1)
        target = item
        if not kanban:
            opener = item.locator(".o_list_record_open_form_view button:visible")
            cell = item.locator("td.o_data_cell:visible:not(:has(a, button, input, select, textarea))").first
            target = opener.first if opener.count() == 1 else cell
            if not target.count():
                raise ToolError(f"{field!r} row {text!r} has no visible open control.", o.diagnose())
        url, widget_node = o.page.url, widget.element_handle()
        o.shot(f"Open {field} {kind} {position + 1}: {text}", [target])
        o._click_target(target)
        try:
            o.page.wait_for_function(
                """([url, widget, selector]) => location.href !== url ||
                    [...document.querySelectorAll(selector)].some(form =>
                        form.getClientRects().length && !form.contains(widget))""",
                arg=[url, widget_node, CARD_FORM], timeout=3000)
        except Exception as exc:
            raise ToolError(f"Opening {text!r} in {field!r} did not show a record form.", o.diagnose()) from exc
        o.settle()
        if o.current is not None:
            o.current.setdefault("embedded_opens", []).append(
                {"field": field, "kind": kind, "position": position + 1, "record": text})
        return [form for form in o.visible(CARD_FORM, o.page, timeout=0)
                if not form.evaluate("(form, widget) => form.contains(widget)", widget_node)]

    def open(self, field, contains, *, row=None):
        """Open one embedded record by its visible text and optional zero-based position."""
        if not self._open_item(field, self._field(field), contains, row=row):
            self.form.o._wait_view(".o_form_view")

    def edit_card(self, field, contains, *, discard=False, **values):
        """Edit a single Kanban card in its own form dialog, then save or discard the change."""
        widget = self._field(field)
        o = self.form.o
        if self._kind(widget) != "kanban":
            raise ToolError(f"{field!r} does not render cards.", o.diagnose())
        relation = self._relation(field)
        dialogs = self._open_item(field, widget, contains)
        if len(dialogs) != 1:
            raise ToolError(f"{field!r} did not open one card form dialog.", o.diagnose())
        return self._edit_dialog(field, dialogs[0], relation, values, discard=discard)

    def link(self, field, contains, *, search_label=None):
        """Link one existing record from an x2many Select dialog using its visible row text."""
        self.link_many(field, [contains], search_label=search_label, search_value=contains)

    def link_many(self, field, records, *, search_label=None, search_value=None):
        """Link several matching rows visible together in a standard many2many picker."""
        records = list(records)
        if not records or any(not norm(text) for text in records) or (search_label and search_value is None):
            raise ToolError("Provide record texts and a search value when a search label is supplied.")
        o, widget = self.form.o, self._field(field)
        if o.rpc.fields(o.model).get(field, {}).get("type") != "many2many":
            raise ToolError(f"{field!r} is not a many2many field.", o.diagnose())
        controls = self._kanban_add_controls(field, widget) if self._kind(widget) == "kanban" else o.visible(vocab.selector("add_line"), widget)
        if len(controls) != 1:
            raise ToolError(f"{field!r} has no unique Add control.", o.diagnose())
        o.shot(f"Link an existing record to {field}", controls)
        o._click_target(controls[0])
        o.settle()
        dialogs = o.visible(f"{MODAL}:has(.o_select_button)", o.page)
        if len(dialogs) != 1:
            raise ToolError(f"{field!r} did not open a record-selection dialog.", o.diagnose())
        dialog = dialogs[0]
        if search_label:
            o.list._search(dialog, search_label, search_value)
        try:
            rows = [self._positioned_item(dialog, ROWS, text) for text in records]
        except NoMatch:
            if search_label:
                raise
            return self._link_by_search(dialog, records)       # the picker shows one page only: find each record with its search box
        self._confirm_rows(dialog, rows)

    def _confirm_rows(self, dialog, rows):
        """Tick the picker rows, one per requested record, and confirm."""
        o = self.form.o
        if len({position for position, _ in rows}) != len(rows):
            raise ToolError("Multiple record texts refer to the same dialog row.", o.diagnose())
        for _, row in rows:
            o.list._select(".o_list_record_selector input[type=checkbox]", row, True)
        o.dialog._confirm_records(dialog)

    def _link_by_search(self, dialog, records):
        """Odoo hides the picker's search box once a row is ticked, so search once, by what the records share, then tick all of them."""
        import os
        o = self.form.o
        term = os.path.commonprefix(records) if len(records) > 1 else records[0]
        if len(term.strip()) < 4:
            raise ToolError(f"The picker shows one page and the records {records!r} share no search text; pass search_label and "
                            f"search_value to o.form.lines.link_many.", o.diagnose())
        o.list._search(dialog, "", term, by_default=True)
        self._confirm_rows(dialog, [self._positioned_item(dialog, ROWS, text) for text in records])

    def click(self, field, record, *, name=None, label=None):
        """Click a unique button inside one embedded row or card."""
        if bool(name) == bool(label):
            raise ToolError("Supply one technical name or visible button label.")
        o, widget = self.form.o, self._field(field)
        selector = CARDS if self._kind(widget) == "kanban" else ROWS
        _, item = self._positioned_item(widget, selector, record)
        buttons = o.visible("button, [role=button]", item, timeout=0)
        matches = [button for button in buttons if o.control._enabled(button) and (
            button.get_attribute("name") == name if name else matches_label(button, norm(label).casefold()))]
        if len(matches) != 1:
            raise ToolError(f"Found {len(matches)} enabled buttons for {name or label!r} in {record!r}.", o.diagnose())
        o.shot(f"Click {name or label} in {record}", matches)
        o._click_target(matches[0])
        o.settle()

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
        return self._fill(field, target.and_(selected), values, replace_tags, index=row)

    def _show_optional(self, table, names):
        o = self.form.o
        missing = [name for name in names if not table.locator(f"th[data-name='{name}']:visible").count()]
        toggle = table.locator(".o_optional_columns_dropdown button:visible")
        if missing and toggle.count() == 1:
            o._click_target(toggle)
            try:
                o.visible(".o-dropdown--menu, .dropdown-menu", o.page, timeout=1)
                for name in missing:
                    boxes = o.visible(f":is(.o-dropdown--menu, .dropdown-menu) input[name='{name}']", o.page, timeout=0)
                    if len(boxes) == 1 and not boxes[0].is_checked():
                        o._click_target(boxes[0])
            finally:
                if toggle.get_attribute("aria-expanded") == "true":
                    o._click_target(toggle)

    def _fill(self, field, row, values, replace_tags, *, new=False, index=None):
        o = self.form.o
        try:
            row.first.wait_for(state="visible", timeout=3000)
        except Exception as e:
            raise ToolError(f"No row opened for editing in table {field!r}.", o.diagnose()) from e
        previous, self.form.row = self.form.row, self._pinned(field, row.first)
        previous_table, self.form.row_table = self.form.row_table, field
        try:
            written = self._write_combined_description(row.first, values)
            for name, value in written.items():
                self._back_to_row(name)
                self.form.set(**{name: value})
            self._reapply_overwritten_numbers(written)
            for name, choices in (replace_tags or {}).items():
                self._replace_tags(name, choices)
        finally:
            self.form.row, self.form.row_table = previous, previous_table
        self.form._shadow("after_line", field, values, new, index)          # warnings only: the simulation follows the row
        return self

    def _pinned(self, field, row):
        """The row as itself, not as "the selected row": Tab in the last column selects a new line, and the next value would go there."""
        key = row.get_attribute("data-id")
        return self._field(field).locator(f'tr[data-id="{key}"]') if isinstance(key, str) and key else row

    def _back_to_row(self, name):
        """Edit the row of this fill again when a key press moved on to another line."""
        o, row = self.form.o, self.form.row
        classes = row.get_attribute("class")
        if not isinstance(classes, str) or "o_data_row" not in classes.split() or "o_selected_row" in classes.split():
            return
        o._click_target(row.locator(f'td[name="{name}"]:visible').first)
        o.settle()
        if "o_selected_row" not in (row.get_attribute("class") or "").split():
            raise ToolError(f"Could not go back to the line being filled to set {name!r}.", o.diagnose())

    def _reapply_overwritten_numbers(self, written):
        """Re-apply explicit numeric columns when an earlier column's async onchange overwrote them."""
        if len(written) < 2:
            return
        stale = {}
        for name, value in written.items():
            if type(value) not in (int, float):
                continue
            self._back_to_row(name)
            try:
                actual = self.form.read(name)
            except ToolError:
                continue
            parsed = _num(actual) if isinstance(actual, str) else None
            if parsed is not None and abs(parsed - float(value)) > 1e-6:
                stale[name] = value
        for name, value in stale.items():
            self._back_to_row(name)
            self.form.set(**{name: value})

    def _replace_tags(self, name, choices):
        """Replace tags after the other line fields have applied their defaults."""
        self.form.clear_tags(name)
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

    def remove(self, field, row_text=None, *, row=None):
        """Remove one visible embedded row by distinctive text or zero-based position."""
        table = self._field(field)
        o = self.form.o
        if self._kind(table) == "kanban":
            raise ToolError(f"{field!r} is rendered as kanban cards: remove one through the card's own dropdown menu "
                            f"(open it on the live page) or unlink it on the parent form.", o.diagnose())
        rows = table.locator(ROWS).all()
        if (row_text is None) == (row is None):
            raise ToolError("Specify exactly one distinctive row label or a zero-based row position.", o.diagnose())
        if row is not None:
            if type(row) is not int or not 0 <= row < len(rows):
                raise ToolError(f"Position {row!r} is outside the {len(rows)} visible rows of {field!r}.", o.diagnose())
            target = rows[row]
        else:
            shown = [norm(" ".join(cells)) for cells in row_values(table)]
            matches = [item for item, text in zip(rows, shown) if norm(row_text) and norm(row_text) in text]
            if len(matches) != 1:
                raise ToolError(f"{len(matches)} rows of {field!r} contain {row_text!r}. Use a unique cell label as row_text "
                                f"or verify a row with expect_line and use row=<index>. Rendered rows: {shown[:5]!r}.", o.diagnose())
            target = matches[0]
        target.locator(".o_list_record_remove button, .o_list_record_remove").first.click()
        o.settle()
