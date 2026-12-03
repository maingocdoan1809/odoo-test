"""List and kanban screens: search through Odoo's own suggestions, ready filters, group-by, rows."""
import re
import time

from .session import FIND_S, ToolError, norm


class ListView:
    def __init__(self, o):
        self.o = o

    def _ensure_list(self):
        if not self.o.visible(".o_searchview_input", self.o.page, timeout=0.5):
            if self.o.visible(".o_breadcrumb a, .o_breadcrumb .breadcrumb-item a", self.o.page, timeout=0.5):
                self.o.back()                              # after Save the form has no search box
            if not self.o.visible(".o_searchview_input", self.o.page, timeout=2):
                raise ToolError("No search box on this screen: open the list first.", self.o.diagnose())

    def _label(self, field):
        if not self.o.model:
            return field
        info = self.o.rpc.fields(self.o.model).get(field)
        return info["string"] if info else field

    def search(self, field, value, open_unique=False):
        """Search `value` in `field` (technical name) by picking Odoo's own 'Search <label> for: <value>' suggestion."""
        o = self.o
        self._ensure_list()
        label = self._label(field)
        box = o.page.locator(".o_searchview_input").first
        box.fill(str(value))
        items = []
        end = time.time() + FIND_S
        while time.time() < end:
            loc = o.page.locator(".o_searchview_autocomplete li, .o_searchview_autocomplete .o-dropdown-item, .o_searchview_autocomplete a")
            items = [loc.nth(i) for i in range(loc.count()) if loc.nth(i).is_visible()]
            if items:
                break
            o.page.wait_for_timeout(100)
        texts = [norm(i.inner_text()) for i in items]
        pick = [i for i, t in zip(items, texts) if re.match(r"^(Search\s+)?" + re.escape(label) + r"\b", t, re.I) or t.lower().startswith(label.lower())]
        if not pick:
            box.fill("")
            raise ToolError(f"The search box offers no '{label}' suggestion for {value!r}. Offered: {texts[:8]}", o.diagnose())
        o.shot(f"Search {label}: {value}", pick[:1])
        pick[0].click()
        o.settle()
        if open_unique:
            return self.open_row(value)

    def rows(self):
        return [norm(r.inner_text()) for r in self.o.visible(".o_data_row", self.o.page, timeout=1)]

    def open_row(self, text):
        o = self.o
        rows = o.visible(".o_data_row, .o_kanban_record:not(.o_kanban_ghost)", o.page)
        hits = [r for r in rows if norm(text).lower() in norm(r.inner_text()).lower()]
        if len(hits) != 1:
            raise ToolError(f"{len(hits)} rows contain {text!r} (need exactly one). Rows: {[norm(r.inner_text())[:80] for r in rows[:8]]}", o.diagnose())
        o.shot(f"Open {text}", hits)
        cell = hits[0].locator("td.o_data_cell").first
        (cell if cell.count() else hits[0]).click()
        o._wait_view(".o_form_view")

    def _menu_item(self, label, kind):
        o = self.o
        tog = o.visible(".o_searchview_dropdown_toggler, .o_control_panel .o_dropdown_toggler_btn", o.page, timeout=1)
        if tog:
            tog[0].click()
        sel = {"filter": ".o_filter_menu .o_menu_item, .o_filter_menu .dropdown-item, span[role=menuitemcheckbox]",
               "group": ".o_group_by_menu .o_menu_item, .o_group_by_menu .dropdown-item"}[kind]
        items = [i for i in o.visible(sel, o.page) if norm(i.inner_text()) == norm(label)]
        if not items:
            all_ = [norm(i.inner_text()) for i in o.visible(sel, o.page, timeout=0)]
            raise ToolError(f"No ready {kind} {label!r}. Available: {all_[:20]}", o.diagnose())
        o.shot(f"{kind} {label}", items[:1])
        items[0].click()
        o.settle()
        o.page.keyboard.press("Escape")

    def filter(self, label):
        self._ensure_list()
        self._menu_item(label, "filter")

    def group(self, label):
        self._ensure_list()
        self._menu_item(label, "group")

    def clear(self):
        o = self.o
        for _ in range(10):
            x = o.visible(".o_searchview_facet .o_facet_remove", o.page, timeout=0)
            if not x:
                break
            x[0].click()
            o.settle()

    def select_all(self):
        cb = self.o.visible("thead .o_list_record_selector input, thead input[type=checkbox]", self.o.page)
        if not cb:
            raise ToolError("No select-all checkbox: is this a list view?", self.o.diagnose())
        cb[0].click(force=True)
        self.o.settle()

    def select_row(self, text):
        rows = [r for r in self.o.visible(".o_data_row", self.o.page) if norm(text).lower() in norm(r.inner_text()).lower()]
        if len(rows) != 1:
            raise ToolError(f"{len(rows)} rows contain {text!r} (need one).", self.o.diagnose())
        rows[0].locator(".o_list_record_selector input, input[type=checkbox]").first.click(force=True)
        self.o.settle()
