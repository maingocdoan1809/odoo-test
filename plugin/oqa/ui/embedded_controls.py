"""Controls of list and Kanban subviews embedded in an Odoo form."""
from .errors import ToolError
from .js import KANBAN_CARDS, LIST_ROWS

PAGER = ".o_x2m_control_panel .o_pager"
ROWS = f"{LIST_ROWS}:visible"
HANDLE = ".o_handle_cell:has(.o_row_handle:not(.o_disabled))"
LINE_DESCRIPTION = ".o_field_product_label_section_and_note_cell"
DESCRIPTION_ROW = ".o_is_line_note, .o_is_line_section, .o_is_line_subsection"
DESCRIPTION_TOGGLE = ".o_field_product_label_section_and_note_cell button.fa-bars"
PRODUCT_DESCRIPTION = f"{LINE_DESCRIPTION} > :is(textarea, div.o_input.fst-italic):visible"


def drop_row(source, ref, *, before):
    """Row index the pointer must enter so Odoo's sortable drops `source` before or after `ref`."""
    up = source > ref
    return ref + (1 if up and not before else -1 if not up and before else 0)


class EmbeddedControls:
    def _write_combined_description(self, row, values):
        """Write a description rendered inside the product cell instead of a separate name column."""
        if "name" not in values:
            return values
        container = row.locator(LINE_DESCRIPTION)
        if container.count() != 1:
            return values
        section = row.evaluate("(row, selector) => row.matches(selector)", DESCRIPTION_ROW)
        if not section and row.locator(".o_field_widget[name=name]:visible").count():
            return values
        values = dict(values)
        if not section and "product_id" in values:
            self.form.set(product_id=values.pop("product_id"))
        editor = container.locator(":is(input, textarea):visible" if section else "textarea:visible")
        toggles = row.locator(f"{DESCRIPTION_TOGGLE}:visible")
        if not editor.count() and toggles.count() == 1:
            self.form.o._click_target(toggles.first)
            self.form.o.settle()
        if editor.count() == 1 and editor.is_editable():
            editor.fill(str(values.pop("name")), timeout=3000)
            editor.blur(timeout=3000)
            self.form.o.settle()
        return values

    def _line_pager(self, widget):
        o = self.form.o
        pagers = o.visible(PAGER, widget, timeout=0)
        if len(pagers) > 1:
            raise ToolError("The embedded field has multiple visible pagers.", o.diagnose())
        return pagers[0] if pagers else None

    def page_range(self, field, *, exact=False):
        """Read the displayed range of an embedded list or Kanban."""
        o, widget = self.form.o, self._field(field)
        kind = self._kind(widget)
        if kind not in {"list", "kanban"}:
            raise ToolError(f"{field!r} has no visible embedded list or Kanban.", o.diagnose())
        pager = self._line_pager(widget)
        if pager is not None:
            return o.list._read_page(pager, exact)
        selector = f"{KANBAN_CARDS}:visible" if kind == "kanban" else ROWS
        count = widget.locator(selector).count()
        return (int(count > 0), count, count)

    def page(self, field, direction):
        """Move only the pager inside the named embedded field."""
        self.form.o.list._move_page(self._require_line_pager(field), direction)

    def page_to(self, field, first, last=None):
        """Enter an inclusive range in the named embedded field's pager."""
        return self.form.o.list._jump_page(self._require_line_pager(field), first, last)

    def _require_line_pager(self, field):
        pager = self._line_pager(self._field(field))
        if pager is None:
            raise ToolError(f"{field!r} has no visible pager.", self.form.o.diagnose())
        return pager

    def reorder(self, field, record, *, before=None, after=None):
        """Drag a named embedded row by its handle to before or after another row."""
        o, widget = self.form.o, self._field(field)
        if (before is None) == (after is None):
            raise ToolError("Specify one destination using before or after.")
        if self._kind(widget) != "list" or o.visible(".o_selected_row", widget, timeout=0):
            raise ToolError("Reordering requires an embedded list with no row in edit mode.", o.diagnose())
        ref = before if before is not None else after
        source_index, source = self._positioned_item(widget, ROWS, record)
        ref_index, target = self._positioned_item(widget, ROWS, ref)
        if source_index == ref_index:
            raise ToolError("Choose a different destination row.")
        offset = -1 if before is not None else 1
        if source_index == ref_index + offset:
            return
        handles = o.visible(HANDLE, source, timeout=0)
        if len(handles) != 1:
            raise ToolError(f"Row {record!r} has no unique enabled drag handle.", o.diagnose())
        handle = handles[0]
        o.shot(f"Reorder {field}: {record} {'before' if before is not None else 'after'} {ref}", [handle, target])
        # Odoo's sortable inserts the row before the row the pointer enters when moving up, after it when moving down.
        # So "after X" while moving up aims at the row below X, and "before X" while moving down at the row above X.
        aim = widget.locator(ROWS).nth(drop_row(source_index, ref_index, before=before is not None))
        aim.scroll_into_view_if_needed(timeout=3000)
        start, end = handle.bounding_box(), aim.bounding_box()
        if not start or not end:
            raise ToolError("The source handle and destination row must be visible together.", o.diagnose())
        x, y = start["x"] + start["width"] / 2, start["y"] + start["height"] / 2
        final_y = end["y"] + end["height"] * 0.5
        hit = "(node, [x, y]) => node.contains(document.elementFromPoint(x, y))"
        if not handle.evaluate(hit, [x, y]) or not aim.evaluate(hit, [x, final_y]):
            raise ToolError("The source handle and destination are not both reachable in the current viewport.",
                            o.diagnose())
        mouse = o.page.mouse
        mouse.move(x, y)
        mouse.down()
        try:
            mouse.move(x, y + (4 if final_y > y else -4), steps=2)       # past Odoo's drag threshold
            for i in range(1, 13):
                mouse.move(x, y + (final_y - y) * i / 12)
                o.page.wait_for_timeout(25)
            o.page.wait_for_timeout(120)
        finally:
            mouse.up()
        o.settle()
        source_index, _ = self._positioned_item(widget, ROWS, record)
        ref_index, _ = self._positioned_item(widget, ROWS, ref)
        if source_index != ref_index + offset:
            raise ToolError(f"Row {record!r} did not reach its requested position.", o.diagnose())
