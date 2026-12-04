"""List and kanban screens: search through Odoo's own suggestions, ready filters, group-by, rows."""
import re
from pathlib import Path

from .. import OqaError
from ..odoo import meta
from .errors import FileNeeded
from .js import IMPORT_PREVIEW, IMPORT_READY, LIST_RECORDS, RECORDS, TOP_LEVEL
from .session import ToolError, norm

IMPORT_LABELS = {"import", "import records", "nhập", "nhập bản ghi", "インポート", "importer"}
IMPORT_TEST_LABELS = {"test", "kiểm tra", "テスト", "tester", "tester l'importation"}
IMPORT_APPLY_LABELS = {"import", "resume", "nhập", "インポート", "importer", "reprendre"}
PAGER = f".o_control_panel .o_pager{TOP_LEVEL}"
GROUP_HEADERS = f".o_list_view{TOP_LEVEL} .o_group_header{TOP_LEVEL}"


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
        o = self.o
        spec = o.screens.get(o.action_xmlid)
        if spec is None and o.action_xmlid:
            try:
                spec = o.screens[o.action_xmlid] = meta.screen(o.rpc, o.action_xmlid)
            except OqaError:
                pass
        search = (spec or {}).get("views", {}).get("search", {})
        match = next((f for f in search.get("fields", []) if f["name"] == field), None)
        if match:
            return match["label"]
        if not o.model:
            return field
        info = o.rpc.fields(o.model).get(field)
        return info["string"] if info else field

    def search(self, field, value, open_unique=False, *, label=None):
        """Search `value` in `field` (technical name) by picking Odoo's own 'Search <label> for: <value>' suggestion."""
        self._ensure_list()
        self._search(self.o.page, label or self._label(field), value)
        if open_unique:
            return self.open_row(value)

    def _search(self, root, label, value):
        o = self.o
        box = root.locator(".o_searchview_input").first
        box.fill(str(value))
        items = o.visible(".o_searchview_autocomplete li, .o_searchview_autocomplete .o-dropdown-item, .o_searchview_autocomplete a", root)
        texts = [norm(i.inner_text()) for i in items]
        pick = [i for i, t in zip(items, texts) if re.match(r"^(Search\s+)?" + re.escape(label) + r"\b", t, re.I) or t.lower().startswith(label.lower())]
        if not pick:
            box.fill("")
            raise ToolError(f"The search box offers no '{label}' suggestion for {value!r}. Offered: {texts[:8]}", o.diagnose())
        o.shot(f"Search {label}: {value}", pick[:1])
        pick[0].click()
        o.settle()

    def rows(self):
        return [norm(r.inner_text()) for r in self.o.visible(RECORDS, self.o.scope(), timeout=1)]

    def import_file(self, filename):
        """Open Odoo's import screen from a toolbar button or Actions menu and upload a file."""
        o = self.o
        if not Path(filename).is_file():
            raise FileNeeded(Path(filename).name, (".csv", ".xlsx"))
        self.open_import()
        upload = o.page.locator(".o_import_action .o_file_input input[type=file], "
                                ".o_file_input:has(button.o_import_file) input[type=file]")
        if not upload.count():
            raise ToolError("The import screen has no file input: open it with o.list.open_import() and inspect the page.", o.diagnose())
        upload.first.set_input_files(str(filename), timeout=3000)
        o._wait_view(IMPORT_PREVIEW)

    def open_import(self):
        """Open Import from the visible toolbar or the list's Actions/gear menu. Safe to call twice."""
        o = self.o
        if o.visible(f"{IMPORT_PREVIEW}, {IMPORT_READY}", o.page, timeout=0):
            return
        self._ensure_list()
        self._open_import_action(try_list=True)
        o._wait_view(IMPORT_READY)

    def _open_import_action(self, *, try_list):
        o = self.o
        direct = [b for b in o.visible("button, a, [role=button]", o.page, timeout=0)
                  if norm(b.inner_text() or b.get_attribute("aria-label") or b.get_attribute("title")).casefold()
                  in IMPORT_LABELS]
        if len(direct) == 1:
            o.shot("Import records", direct)
            o._click_target(direct[0])
        else:
            o._open_actions()
            menu = o.visible(".o_import_menu", o.page, timeout=1)
            if len(menu) != 1:
                menu = [item for item in o.visible(".o-dropdown--menu .dropdown-item, .dropdown-menu .dropdown-item", o.page)
                        if norm(item.inner_text() or item.get_attribute("aria-label")).casefold() in IMPORT_LABELS]
            if not menu and try_list and o.visible(f".o_kanban_view{TOP_LEVEL}", o.page, timeout=0):
                o.page.keyboard.press("Escape")
                self.switch("list")
                return self._open_import_action(try_list=False)
            if len(menu) != 1:
                raise ToolError(f"Could not find one Import action in the list toolbar or Actions menu. Visible candidates: "
                                f"{[norm(x.inner_text()) for x in o.visible('.o-dropdown--menu .dropdown-item, .dropdown-menu .dropdown-item', o.page, timeout=0)[:20]]}",
                                o.diagnose())
            o.shot("Actions > Import", menu)
            o._click_target(menu[0])

    def import_apply(self, *, test=False):
        """Run the import screen's Test or Import/Resume button after o.list.import_file(path)."""
        o = self.o
        if not o.visible(IMPORT_PREVIEW, o.page, timeout=0):
            raise ToolError("There is no import preview to apply: upload the file with o.list.import_file(path) first.", o.diagnose())
        wanted = IMPORT_TEST_LABELS if test else IMPORT_APPLY_LABELS
        buttons = [b for b in o.visible(".o_import_action button, .o_control_panel button", o.page, timeout=1)
                   if norm(b.inner_text() or b.get_attribute("aria-label")).casefold() in wanted]
        if len(buttons) != 1:
            visible = [norm(b.inner_text()) for b in o.visible(".o_control_panel button, .o_import_action button", o.page, timeout=0)]
            raise ToolError(f"The import screen has {len(buttons)} buttons for {'Test' if test else 'Import'}. "
                            f"Visible: {visible}. Click the intended one with o.click(label=...).", o.diagnose())
        o.shot("Test the import" if test else "Import the file", buttons)
        o._click_target(buttons[0])
        o.settle()
        return self

    def switch(self, mode):
        """Switch to the named Odoo view type through the control panel."""
        if not re.fullmatch(r"[a-z_]+", mode):
            raise ToolError(f"Invalid Odoo view type {mode!r}.")
        o = self.o
        selector = f".o_{mode}_view{TOP_LEVEL}"
        if o.visible(selector, o.scope(), timeout=0):
            return
        buttons = o.visible(f".o_cp_switch_buttons button.o_{mode}", o.page)
        if not buttons and o.visible(".o_form_view .o_breadcrumb a, .o_form_view .o_control_panel .breadcrumb-item a", o.page, timeout=0):
            o.back()
            if o.visible(selector, o.scope(), timeout=0):
                return
            buttons = o.visible(f".o_cp_switch_buttons button.o_{mode}", o.page)
        if len(buttons) != 1:
            raise ToolError(f"The control panel does not have a unique {mode!r} view button.", o.diagnose())
        o.shot(f"Switch to {mode} view", buttons)
        buttons[0].click()
        o._wait_view(selector)

    def open_row(self, text):
        o = self.o
        rows = o.visible(RECORDS, o.scope())
        hits = [r for r in rows if norm(text).lower() in norm(r.inner_text()).lower()]
        if len(hits) != 1:
            raise ToolError(f"{len(hits)} rows contain {text!r} (need exactly one). Rows: {[norm(r.inner_text())[:80] for r in rows[:8]]}", o.diagnose())
        row = hits[0]
        target = row
        if "o_data_row" in (row.get_attribute("class") or "").split():
            opener = row.locator(".o_list_record_open_form_view button:visible")
            cells = row.locator("td.o_data_cell.o_field_cell:visible:not(:has(a, button, input, select, textarea, [role=button]))")
            matching = cells.filter(has_text=re.compile(re.escape(norm(text)), re.I))
            target = opener.first if opener.count() else (matching.first if matching.count() else cells.first)
            if not target.count():
                raise ToolError(f"The row containing {text!r} has no safe open control.", o.diagnose())
        o.shot(f"Open {text}", [target])
        o._click_target(target)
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

    def _pager(self):
        o = self.o
        pagers = o.visible(PAGER, o.scope(), timeout=0)
        if len(pagers) != 1:
            raise ToolError("There is no unique pager in the current control panel.", o.diagnose())
        return pagers[0]

    def _page_range(self, pager):
        value = norm(pager.locator(".o_pager_value").inner_text(timeout=1500))
        limit = norm(pager.locator(".o_pager_limit").inner_text(timeout=1500))
        if "+" in limit:
            raise ToolError("The pager still shows an approximate total. Call o.list.page_range(exact=True).",
                            self.o.diagnose())
        indexes = [int(re.sub(r"\D", "", part)) for part in re.split(r"\s*[-–]\s*", value) if re.search(r"\d", part)]
        total = re.sub(r"\D", "", limit)
        if not indexes or not total:
            raise ToolError(f"Cannot read the pager range {value!r} and total {limit!r}.", self.o.diagnose())
        return indexes[0], indexes[-1], int(total)

    def page_range(self, *, exact=False):
        """Read the visible inclusive page range and total. Resolve Odoo's lazy total when requested."""
        pager = self._pager()
        lazy = self.o.visible(".o_pager_limit_fetch", pager, timeout=0)
        if exact and len(lazy) == 1:
            self.o._click_target(lazy[0])
            self.o.settle()
        return self._page_range(pager)

    def page(self, direction):
        """Advance or move back one page using the main pager of the current screen."""
        if direction not in {"next", "previous"}:
            raise ToolError("Page direction must be 'next' or 'previous'.")
        o = self.o
        pager = self._pager()
        buttons = o.visible(f".o_pager_{direction}", pager, timeout=0)
        if len(buttons) != 1 or not buttons[0].is_enabled():
            raise ToolError(f"The current pager has no enabled {direction} button.", o.diagnose())
        o.shot(f"Page {direction}", buttons)
        o._click_target(buttons[0])
        o.settle()

    def _groups(self):
        o = self.o
        groups = []
        for header in o.visible(GROUP_HEADERS, o.scope(), timeout=0):
            label = header.locator(".o_group_name > div").evaluate(
                "el => [...el.childNodes].filter(n => n.nodeType === Node.TEXT_NODE).map(n => n.textContent).join(' ')")
            match = re.fullmatch(r"(.*?)\s*\(([\d.,\s]+)\)", norm(label))
            if match:
                groups.append((match[1], int(re.sub(r"\D", "", match[2])), header))
        if not groups:
            raise ToolError("No visible grouped-list headers with counts were found.", o.diagnose())
        return groups

    def expand_group(self, label, *, expanded=True):
        groups = [group for name, _, group in self._groups() if name == norm(label)]
        o = self.o
        if len(groups) != 1:
            raise ToolError(f"Found {len(groups)} visible groups named {label!r}.", o.diagnose())
        group = groups[0]
        opened = "o_group_open" in (group.get_attribute("class") or "").split()
        if opened != expanded:
            o.shot(f"{'Expand' if expanded else 'Fold'} {label}", [group])
            o._click_target(group.locator(".o_group_name"))
            o.settle()

    def select_all(self, *, selected=True):
        selector = f".o_list_view{TOP_LEVEL} thead .o_list_record_selector input[type=checkbox]{TOP_LEVEL}"
        self._select(selector, self.o.scope(), selected)

    def select_row(self, text, *, selected=True):
        rows = [r for r in self.o.visible(LIST_RECORDS, self.o.scope()) if norm(text).casefold() in norm(r.inner_text()).casefold()]
        if len(rows) != 1:
            raise ToolError(f"{len(rows)} rows contain {text!r} (need one).", self.o.diagnose())
        self._select(".o_list_record_selector input[type=checkbox]", rows[0], selected)

    def _select(self, selector, root, selected):
        o = self.o
        boxes = o.visible(selector, root, timeout=0)
        if len(boxes) != 1:
            raise ToolError("There is no unique record-selection checkbox in the requested scope.", o.diagnose())
        boxes[0].set_checked(selected, timeout=3000)
        o.settle()
