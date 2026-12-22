"""List and kanban screens: search through Odoo's own suggestions, ready filters, group-by, rows."""
import re
import time
from pathlib import Path

from .. import OqaError
from ..odoo import meta
from .calendar_view import CalendarView
from . import vocab
from .errors import FileNeeded
from .hierarchy import Hierarchy
from .js import IMPORT_PREVIEW, IMPORT_READY, RECORDS, TOP_LEVEL
from .inline_list import InlineList
from .list_groups import ListGroups
from .list_selection import ListSelection
from .record_views import RecordViews
from .reports import ReportViews
from .search_rules import SearchRules
from .transfers import ImportMapping
from .session import ToolError, norm

IMPORT_LABELS = {"import", "import records", "nhập", "nhập bản ghi", "インポート", "importer"}
IMPORT_TEST_LABELS = {"test", "kiểm tra", "テスト", "tester", "tester l'importation"}
IMPORT_APPLY_LABELS = {"import", "resume", "nhập", "インポート", "importer", "reprendre"}
PAGER = f".o_control_panel .o_pager{TOP_LEVEL}"
LIST_HEADERS = f".o_list_view{TOP_LEVEL} thead th[data-name]{TOP_LEVEL}"


class ListView(SearchRules, ListGroups, ListSelection, ImportMapping, CalendarView, RecordViews, ReportViews, InlineList, Hierarchy):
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
        self._search(self.o.page, label or self._label(field), value, by_default=field in {"name", "display_name"})
        if open_unique:
            return self.open_row(value)

    def _search(self, root, label, value, by_default=False):
        """by_default: the record name is searched by the first suggestion Odoo offers (its default quick search), whatever the
        search view calls that field ("Product" for a product's name), when no suggestion carries the model's own label."""
        o = self.o
        box = root.locator(vocab.selector("search_input")).first
        box.fill(str(value))
        items = o.visible(".o_searchview_autocomplete li, .o_searchview_autocomplete .o-dropdown-item, .o_searchview_autocomplete a", o.page)
        texts = [norm(i.inner_text()) for i in items]
        prefix = r"(?:Search\s+|検索\s*|Tìm kiếm\s+)"
        pick = [i for i, t in zip(items, texts)
                if re.match(rf"^(?:{prefix})?{re.escape(label)}(?:\b|[\s:：]|$)", t, re.I)
                or t.lower().startswith(label.lower())]
        if not pick and by_default:
            offered = [i for i, t in zip(items, texts) if re.match(prefix, t, re.I)]
            pick = offered[:1]
        if not pick:
            box.fill("")
            raise ToolError(f"The search box offers no '{label}' suggestion for {value!r}. Offered: {texts[:8]}", o.diagnose())
        facets = root.locator(".o_searchview_facet")
        has_count = callable(getattr(facets, "count", None))
        before = facets.count() if has_count else None
        was = [norm(f.inner_text()) for f in facets.all()] if isinstance(before, int) else None
        o.shot(f"Search {label}: {value}", pick[:1])
        if hasattr(o, "_click_target"):
            o._click_target(pick[0])
        else:
            pick[0].click()
        if isinstance(before, int):                       # a real locator; the unit tests that stub the page have no facets to count
            self._facet_added(facets, was, label, value, texts)
        o.settle()

    def _facet_added(self, facets, was, label, value, offered):
        """Wait for the facet. A selection or relation field first expands its suggestion into the options: choose the one that is the
        value. When nothing was filtered, say so: a search that silently filters nothing makes every later row check meaningless."""
        o = self.o
        shown = lambda: [norm(f.inner_text()) for f in facets.all()]            # noqa: E731
        end = time.time() + 2
        while time.time() < end and shown() == was:
            time.sleep(0.05)
        if shown() != was:
            return
        items = o.visible(".o_searchview_autocomplete .o-dropdown-item", o.page, timeout=1)
        options = [(i, norm(i.inner_text())) for i in items if norm(i.inner_text()) not in offered]
        want = norm(value).casefold()
        pick = next((i for i, t in options if t.casefold() == want), None) or next((i for i, t in options if want in t.casefold()), None)
        if pick is not None:
            o._click_target(pick) if hasattr(o, "_click_target") else pick.click()
            end = time.time() + 2
            while time.time() < end and shown() == was:
                time.sleep(0.05)
        if shown() == was:
            raise ToolError(f"Searching {label} for {value!r} added no filter. Options it offers: {[t for _, t in options][:10]}", o.diagnose())

    def _active_view(self):
        o = self.o
        if hasattr(o, "current_view") and callable(o.current_view):
            view = o.current_view()
            if isinstance(view, str) and view:
                return view
        default = getattr(o, "default_view", None)
        return default if isinstance(default, str) and default else None

    def _switch_to_records_view(self, *, optional=False):
        o = self.o
        modes = getattr(o, "action_view_modes", None)
        preferred = [m for m in ("list", "kanban") if not isinstance(modes, (list, tuple)) or not modes or m in modes]
        for mode in (*preferred, *(m for m in ("list", "kanban") if m not in preferred)):
            if o.visible(f".o_cp_switch_buttons button.o_{mode}", o.page, timeout=0):
                self.switch(mode)
                return True
        if not optional:
            raise ToolError(f"Active view {self._active_view()!r} cannot open rows directly and has no list/kanban view switcher.", o.diagnose())
        return False

    def rows(self):
        view = self._active_view()
        if view == "hierarchy":
            return self.hierarchy_nodes()
        if view in {"calendar", "pivot", "graph", "activity"}:
            self._switch_to_records_view(optional=True)
        items = self.o.visible(RECORDS, self.o.scope(), timeout=1)
        if not items and self.o.visible(f".o_hierarchy_view{TOP_LEVEL}", self.o.scope(), timeout=0):
            return self.hierarchy_nodes()
        return [norm(r.inner_text()) for r in items]

    def import_file(self, filename):
        """Open Odoo's import screen from a toolbar button or Actions menu and upload a file."""
        o = self.o
        if not Path(filename).is_file():
            raise FileNeeded(Path(filename).name, (".csv", ".xlsx"))
        o.shot_file(filename, f"File to import: {Path(filename).name}")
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
        o._click_target(buttons[0])
        o._wait_view(selector)

    def _kanban_can_open(self):
        o = self.o
        screens = getattr(o, "screens", None)
        xmlid = getattr(o, "action_xmlid", None)
        if not isinstance(screens, dict) or not isinstance(xmlid, str):
            return True
        attrs = ((screens.get(xmlid) or {}).get("views") or {}).get("kanban", {}).get("attrs") or {}
        val = attrs.get("can_open")
        return str(val).strip().lower() not in {"0", "false"} if val is not None else True

    def _kanban_open_target(self, card, text):
        openers = card.locator(
            "a.oe_kanban_action:not([name]):not([type]):visible, a[type='open']:visible, a[data-type='open']:visible"
        )
        if openers.count():
            matching = openers.filter(has_text=re.compile(re.escape(norm(text)), re.I))
            return matching.first if matching.count() else openers.first
        global_click = card.locator(".oe_kanban_global_click:visible, .oe_kanban_global_click_edit:visible")
        if global_click.count():
            return global_click.first
        return card if self._kanban_can_open() else None

    def _open_kanban_card(self, card, text):
        o = self.o
        target = self._kanban_open_target(card, text)
        if target is not None:
            o.shot(f"Open {text}", [target])
            o._click_target(target)
            if target is not card:
                o._wait_view(".o_form_view")
                return
            if o.visible(".o_form_view", o.page, timeout=3):
                o._wait_view(".o_form_view")
                return
        if o.visible(".o_dropdown_kanban button", card, timeout=0):
            with self._kanban_card_menu(text, None) as menu:
                openers = menu.locator(
                    "a.oe_kanban_action:not([name]):not([type]):visible, [type='open']:visible, [data-type='open']:visible"
                )
                if openers.count():
                    o.shot(f"Open {text} from Kanban menu", [openers.first])
                    o._click_target(openers.first)
                    o._wait_view(".o_form_view")
                    return
        if o.visible(".o_cp_switch_buttons button.o_list", o.page, timeout=0):
            self.switch("list")
            return self.open_row(text)
        o._wait_view(".o_form_view")

    def open_row(self, text):
        o = self.o
        view = self._active_view()
        if view == "hierarchy":
            return self.hierarchy_open(text)
        if view in {"calendar", "pivot", "graph", "activity"}:
            self._switch_to_records_view()
        rows = o.visible(RECORDS, o.scope())
        if not rows:
            if o.visible(f".o_hierarchy_view{TOP_LEVEL}", o.scope(), timeout=0):
                return self.hierarchy_open(text)
            if self._switch_to_records_view(optional=True):
                rows = o.visible(RECORDS, o.scope())
        hits = [r for r in rows if norm(text).lower() in norm(r.inner_text()).lower()]
        if rows and not hits and self.search_row(text):
            hits = self.rows_showing(text)
        if len(hits) != 1:
            raise ToolError(f"{len(hits)} rows contain {text!r} (need exactly one). Rows: {[norm(r.inner_text())[:80] for r in rows[:8]]}", o.diagnose())
        row = hits[0]
        classes = (row.get_attribute("class") or "").split()
        if "o_kanban_record" in classes:
            return self._open_kanban_card(row, text)
        target = row
        if "o_data_row" in classes:
            opener = row.locator(".o_list_record_open_form_view button:visible")
            cells = row.locator("td.o_data_cell.o_field_cell:visible:not(:has(a, button, input, select, textarea, [role=button]))")
            matching = cells.filter(has_text=re.compile(re.escape(norm(text)), re.I))
            target = opener.first if opener.count() else (matching.first if matching.count() else cells.first)
            if not target.count():
                raise ToolError(f"The row containing {text!r} has no safe open control.", o.diagnose())
        o.shot(f"Open {text}", [target])
        o._click_target(target)
        o._wait_view(".o_form_view")

    def facets(self):
        """Read visible search facets, preserving how Odoo groups their values."""
        return [[norm(value) for value in facet.locator(".o_facet_value:visible").all_inner_texts()]
                for facet in self.o.visible(".o_searchview_facet", self.o.scope(), timeout=0)]

    def columns(self):
        """Read the technical names of visible main-list columns."""
        return [header.get_attribute("data-name")
                for header in self.o.visible(LIST_HEADERS, self.o.scope(), timeout=0)]

    def set_column(self, field, *, visible=True):
        """Show or hide an optional column through Odoo's column picker."""
        o = self.o
        if (field in self.columns()) == visible:
            return
        toggles = o.visible(f".o_list_view{TOP_LEVEL} .o_optional_columns_dropdown button", o.scope(), timeout=0)
        if len(toggles) != 1:
            raise ToolError("The main list has no unique optional column picker.", o.diagnose())
        toggle = toggles[0]
        if toggle.get_attribute("aria-expanded") != "true":
            o._click_target(toggle)
        try:
            boxes = o.visible(".o-dropdown--menu input[type=checkbox][name], .dropdown-menu input[type=checkbox][name]",
                              o.page, timeout=1)
            matches = [box for box in boxes if box.get_attribute("name") == field]
            if len(matches) != 1:
                options = [box.get_attribute("name") for box in boxes]
                raise ToolError(f"Expected one optional column {field!r}. Available: {options}", o.diagnose())
            o.shot(f"{'Show' if visible else 'Hide'} column {field}", matches)
            matches[0].set_checked(visible, timeout=3000)
            o.settle()
        finally:
            if toggle.get_attribute("aria-expanded") == "true":
                o._click_target(toggle)
        if (field in self.columns()) != visible:
            raise ToolError(f"Column {field!r} did not change visibility.", o.diagnose())

    def _header(self, field):
        o = self.o
        headers = o.visible(LIST_HEADERS, o.scope(), timeout=0)
        matches = [header for header in headers if header.get_attribute("data-name") == field]
        if len(matches) != 1:
            names = [header.get_attribute("data-name") for header in headers]
            raise ToolError(f"Expected one visible column {field!r}. Visible columns: {names}", o.diagnose())
        return matches[0]

    @staticmethod
    def _sort_direction(header):
        aria = header.get_attribute("aria-sort")
        if aria in {"ascending", "descending"}:
            return aria
        for direction, suffix in (("ascending", "asc"), ("descending", "desc")):
            if header.locator(f".o_list_sortable_icon.fa-sort-{suffix}").count():
                return direction
        return None

    def sort(self, field, direction="ascending"):
        """Sort the main list by a technical column name and verify the visible sort marker."""
        if direction not in {"ascending", "descending"}:
            raise ToolError("Sort direction must be 'ascending' or 'descending'.")
        o = self.o
        for _ in range(2):
            header = self._header(field)
            if self._sort_direction(header) == direction:
                return
            if "o_column_sortable" not in (header.get_attribute("class") or "").split():
                raise ToolError(f"Column {field!r} is not sortable.", o.diagnose())
            o.shot(f"Sort {field} {direction}", [header])
            o._click_target(header)
            o.settle()
        if self._sort_direction(self._header(field)) != direction:
            raise ToolError(f"Column {field!r} did not sort {direction}.", o.diagnose())

    def clear(self):
        from .search_stability import fingerprint, wait

        o = self.o
        for _ in range(10):
            x = o.visible(".o_searchview_facet .o_facet_remove", o.scope(), timeout=0)
            if not x:
                return
            before = fingerprint(o)
            x[0].click()
            wait(o, before)
        if o.visible(".o_searchview_facet .o_facet_remove", o.scope(), timeout=0):
            raise ToolError("Odoo still shows active filters after clearing them.", o.diagnose())

    def _pager(self, root=None):
        o = self.o
        pagers = o.visible(PAGER, root if root is not None else o.scope(), timeout=0)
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
        return self._read_page(self._pager(), exact)

    def _read_page(self, pager, exact):
        lazy = self.o.visible(".o_pager_limit_fetch", pager, timeout=0)
        if exact and len(lazy) == 1:
            self.o._click_target(lazy[0])
            self.o.settle()
        return self._page_range(pager)

    def page(self, direction):
        """Advance or move back one page using the main pager of the current screen."""
        self._move_page(self._pager(), direction)

    def page_to(self, first, last=None):
        """Enter an inclusive range in the main records pager."""
        o = self.o
        if o.visible(".o_list_view .o_data_row.o_selected_row", o.scope(), timeout=0):
            raise ToolError("Save or discard the edited list row before changing pages.", o.diagnose())
        return self._jump_page(self._pager(), first, last)

    def _jump_page(self, pager, first, last=None):
        o = self.o
        last = first if last is None else last
        if type(first) is not int or type(last) is not int or not 1 <= first <= last:
            raise ToolError("A pager range needs increasing positive whole-number positions.")
        _, _, total = self._read_page(pager, True)
        if last > total:
            raise ToolError(f"Requested page {first}-{last} exceeds the displayed total {total}.", o.diagnose())
        counters = o.visible("span.o_pager_value", pager, timeout=0)
        if len(counters) != 1:
            raise ToolError("The pager has no unique range control.", o.diagnose())
        o.shot(f"Enter pager range {first}-{last}", counters)
        o._click_target(counters[0])
        inputs = o.visible("input.o_pager_value", pager, timeout=1)
        if len(inputs) != 1 or not inputs[0].is_editable():
            raise ToolError("This pager has no editable range input.", o.diagnose())
        editor = inputs[0]
        editor.fill(str(first) if first == last else f"{first}-{last}", timeout=3000)
        editor.press("Enter", timeout=3000)
        editor.wait_for(state="hidden", timeout=5000)
        o.settle()
        actual = self._read_page(pager, True)
        if actual[:2] != (first, last):
            raise ToolError(f"Pager did not apply range {first}-{last}; it shows {actual[0]}-{actual[1]}.",
                            o.diagnose())
        return actual

    def _move_page(self, pager, direction):
        if direction not in {"next", "previous"}:
            raise ToolError("Page direction must be 'next' or 'previous'.")
        o = self.o
        buttons = o.visible(f".o_pager_{direction}", pager, timeout=0)
        if len(buttons) != 1 or not buttons[0].is_enabled():
            raise ToolError(f"The current pager has no enabled {direction} button.", o.diagnose())
        o.shot(f"Page {direction}", buttons)
        o._click_target(buttons[0])
        o.settle()
