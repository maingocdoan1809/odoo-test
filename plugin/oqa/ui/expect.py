"""expect_*: every check reads the screen and takes the evidence picture (PLAN.md §4b: no check ever reads RPC)."""
import datetime as dt
import re
import time
from contextlib import contextmanager, suppress

from .. import OqaError
from .downloads import DownloadedFile, FileChecks
from .errors import ExpectFailed, ToolError, holds, norm, number_on_screen
from .field_reasons import impossible_value, missing_column
from .js import CALENDAR_POPOVER, CELL_VALUE, IMPORT_PREVIEW, IMPORT_READY, QUIET, RECORDS, RECORD_VIEWS, TOP_LEVEL
from .view_checks import ViewChecks

FIND_S = 3.0
LOAD_S = 30.0          # a list check waits this long for a slow Odoo: rows of the old list prove nothing
VIEWS = {"form": ".o_form_view", "records": RECORD_VIEWS, "import_screen": IMPORT_READY, "import": IMPORT_PREVIEW, "calendar_popover": CALENDAR_POPOVER}
VIEWS.update({mode: f".o_{mode}_view{TOP_LEVEL}" for mode in ("list", "kanban", "calendar", "graph", "pivot", "activity", "hierarchy")})

PAGE_VIEWS = {"form", "records", "list", "kanban", "calendar", "graph", "pivot", "activity", "hierarchy"}


def _showing(o, root, text):
    """The visible elements that show `text`. Hidden copies may come first."""
    found = root.get_by_text(text, exact=False)
    for i in range(found.count()):
        item = found.nth(i)
        if item.is_visible() and (not re.search(r"^\d|\d$", norm(text)) or o._holds(item.evaluate("e => e.innerText || e.value || ''"), text)):
            yield item


NUMBERS = {"integer", "float", "monetary"}
TEXTS = {"char", "text", "html", "selection", "many2one", "reference"}
DATES = {"date", "datetime"}


class Expects(ViewChecks, FileChecks):
    def expect_menu(self, path, *, visible=True):
        """Check a live Odoo menu path in the current profile and mode."""
        matches = self.control._menu_path(path)
        actual = bool(matches)
        targets = matches or self.visible(".o_main_navbar", self.page, timeout=0)[:1]
        detail = f"Menu {path!r}: visible={actual}"
        if actual != visible:
            self.shot(detail, targets, ok=False)
            raise ExpectFailed(detail, visible, actual)
        self._check("menu", detail, targets)
        return actual

    def expect_company(self, name):
        """Verify the active company shown by the navbar."""
        actual = self.control.current_company()
        target = self.control._company_button()
        if actual != norm(name):
            detail = f"Company: expected {name!r}, got {actual!r}"
            self.shot(detail, [target], ok=False)
            raise ExpectFailed(detail, name, actual)
        self._check("company", f"Active company: {actual}", [target])
        return actual

    def expect_companies(self, names):
        """Verify the set of companies enabled in the standard company selector."""
        expected = sorted(norm(name) for name in names)
        actual = sorted(item["name"] for item in self.control.companies() if item["selected"])
        return self._expect_view_value("selected_companies", actual, expected, [self.control._company_button()])

    def expect_selection(self, count):
        """Check the count of selected records in the list or Kanban toolbar."""
        self.settle()
        actual = self.list.selection_count()
        targets = self.visible(".o_control_panel", self.scope(), timeout=0)[:1]
        detail = f"Selected records: expected {count}, got {actual}"
        if actual != count:
            self.shot(detail, targets, ok=False)
            raise ExpectFailed(detail, count, actual)
        self._check("selection", detail, targets)
        return actual

    def expect_input(self, label, *, equals, scope="active"):
        """Verify and frame the displayed value of an input addressed by its label."""
        self.settle()
        control = self.control._labeled_input(label, scope)
        actual = control.input_value(timeout=3000)
        if actual != str(equals):
            detail = f"Input {label!r}: expected {equals!r}, got {actual!r}"
            self.shot(detail, [control], ok=False)
            raise ExpectFailed(detail, equals, actual)
        self._check("input", f"{label}: {actual!r}", [control], expected=equals)
        return actual

    def expect_download(self, download, *, filename=None, suffix=None, header=None, rows=None, contains=None):
        """Verify a browser-delivered file is nonempty and matches the expected filename. For .xlsx/.csv also its content:
        header=[first row], rows=[[...]] (the body exactly, any order), contains=[[...]] (rows that must be present)."""
        if not isinstance(download, DownloadedFile):
            raise ToolError("Pass the result of a browser download helper.")
        actual = {"filename": download.filename, "bytes": download.size}
        if (download.size <= 0 or (filename is not None and download.filename != filename)
                or (suffix is not None and not download.filename.casefold().endswith(suffix.casefold()))):
            wanted = {"filename": filename, "suffix": suffix, "bytes": "> 0"}
            raise ExpectFailed(f"Download expected {wanted}, got {actual}", wanted, actual)
        from .downloads import file_shot
        file_shot(self, download.path, f"Content of the downloaded file {download.filename}")
        if header is not None or rows is not None or contains is not None:
            from .downloads import check_table
            diff = check_table(download.path, header=header, rows=rows, contains=contains)
            if diff:
                raise ExpectFailed(f"Downloaded file content differs: expected {diff[0]}, got {diff[1]}", *diff)
        self._check("download", f"Browser downloaded {download.filename!r} ({download.size} bytes)" + (" with the expected content" if header or rows or contains else ""))
        return download.path

    def shot_file(self, path, caption=None):
        """Evidence picture of the rows inside an .xlsx/.csv (a file to import, or one just exported). Returns the picture's path."""
        from .downloads import file_shot
        item = file_shot(self, path, caption or f"Content of {path}")
        return item and item["path"]

    def expect_column(self, field, *, visible=True, sort=None, table=None):
        """Check a column in the main list or a named table on the active form."""
        if sort is not None and (not visible or sort not in {"ascending", "descending"}):
            raise ToolError("Sort checks require a visible column and an ascending or descending direction.")
        self.settle()
        if table is None:
            views = self.visible(VIEWS["list"], self.scope(), timeout=0)
            if len(views) != 1:
                raise ToolError("Column checks require one active main list or a named embedded table.", self.diagnose())
            present = field in self.list.columns()
            targets = [self.list._header(field)] if present else views
        else:
            widget = self.form.lines._field(table)
            if self.form.lines._kind(widget) != "list":
                raise ToolError(f"{table!r} does not render an embedded list.", self.diagnose())
            headers = self.visible("thead th[data-name]", widget, timeout=0)
            targets = [header for header in headers if header.get_attribute("data-name") == field]
            if len(targets) > 1:
                raise ToolError(f"Table {table!r} has multiple visible columns named {field!r}.", self.diagnose())
            present = bool(targets)
            targets = targets or [widget]
        actual = self.list._sort_direction(targets[0]) if present and sort is not None else present
        expected = sort if sort is not None else visible
        name = f"{table}.{field}" if table else field
        detail = f"Column {name!r}: expected {expected!r}, got {actual!r}"
        if actual != expected:
            self.shot(detail, targets, ok=False)
            raise ExpectFailed(detail, expected, actual)
        self._check("column", f"Column {name!r}: {actual!r}", targets)

    def expect_control_state(self, label, *, scope="active", role="button", visible=True, enabled=None):
        """Check a control by its visible label, title, or accessible name."""
        if not visible and enabled is not None:
            raise ToolError("A hidden control has no visible enabled state.")
        self.settle()
        actual, targets = self.control._state(label, scope, role)
        wanted = {"visible": visible}
        if enabled is not None:
            wanted["enabled"] = enabled
        root = self.control._root(scope)
        targets = targets or ([root] if root is not self.page else self.visible(".o_content, .o_control_panel", root, timeout=0)[:1])
        if any(actual[key] != value for key, value in wanted.items()):
            detail = f"{label} ({scope}): expected {wanted}, got {actual}"
            self.shot(detail, targets, ok=False)
            raise ExpectFailed(detail, wanted, actual)
        self._check("control_state", f"{label} ({scope}): {wanted}", targets)
        return actual

    def expect_field_state(self, name, *, visible=True, readonly=None, required=None):
        """Check visibility and Odoo modifiers in the active form."""
        if not visible and (readonly is not None or required is not None):
            raise ToolError("A hidden field has no visible readonly or required modifier.")
        self.settle()
        actual = self.form.field_state(name)
        wanted = {"visible": visible}
        modifiers = {key: value for key, value in (("readonly", readonly), ("required", required))
                     if value is not None}
        wanted.update(modifiers)
        targets = self.form._state_widgets(name) or self.visible(".o_form_view", self.scope(), timeout=0)[:1]
        if actual["visible"] != visible or any(
                widget[key] != value for widget in actual["widgets"] for key, value in modifiers.items()):
            detail = f"{name}: expected {wanted}, got {actual}"
            self.shot(detail, targets, ok=False)
            raise ExpectFailed(detail, wanted, actual)
        self._check("field_state", f"{name}: {wanted}", targets)
        return actual

    def _separators(self):
        """(decimal point, thousands separator) of the signed-in user's language, which is how Odoo writes every number on screen."""
        code = (getattr(self.rpc, "user_context", None) or {}).get("lang") or "en_US"
        known = self.__dict__.setdefault("_number_formats", {})
        if code not in known:
            try:
                rows = self.rpc.search_read("res.lang", [["code", "=", code]], ["decimal_point", "thousands_sep"], limit=1)
            except OqaError as error:
                raise ToolError(f"Cannot read how {code} writes numbers: {error}", self.diagnose()) from error
            row = rows[0] if rows else {}
            known[code] = row.get("decimal_point") or ".", row.get("thousands_sep", ",") or ""
        return known[code]

    def _number(self, value, monetary=True):
        if not re.search(r"\d", str(value)):
            return None
        return number_on_screen(value, *self._separators(), monetary=monetary)

    def _same_number(self, actual, expected):
        """A number is compared as a number: `1.500,00` on a Vietnamese screen is 1500."""
        if type(expected) in (int, float):
            return self._number(actual) == expected
        wanted = self._number(expected, monetary=False)
        return wanted is not None and self._number(actual, monetary=False) == wanted

    def _holds(self, text, wanted):
        """The screen text has `wanted` in it, whatever the letter case, and not as a piece of a longer number."""
        return holds(norm(text).lower(), norm(wanted).lower(), self._separators)

    def _type_of(self, name, table=None):
        """The Odoo type of a field of the record on screen, or of a column of its `table`. Empty when the model is not known."""
        if not self.model:
            return ""
        try:
            fields = self.rpc.fields(self.model)
            if table:
                fields = self.rpc.fields(fields[table]["relation"])
            return fields[name]["type"]
        except (OqaError, KeyError, TypeError):
            return ""

    def _same_date(self, kind, actual, expected):
        """A date a testcase writes year first is compared as a date, whatever the format of the user's language."""
        if not isinstance(expected, str) or not re.match(r"\d{4}([-/])\d\d\1\d\d(?!\d)", expected.strip()):
            return False
        value = expected.strip().replace("/", "-")
        try:
            return actual == norm(self.data.format_date(value, with_time=kind == "datetime" and len(value) > 10))
        except ValueError:
            return False

    def _equal(self, kind, actual, expected):
        """Same value by the type of the field: a code `0900` is not `900`, an amount `900.00` is. A field of unknown type may be a number."""
        if actual == norm(expected):
            return True
        if kind in DATES:
            return self._same_date(kind, actual, expected)
        return kind not in TEXTS and self._same_number(actual, expected)

    def _contains(self, kind, actual, wanted):
        """A number field is one number, so it is compared whole. A text field has any piece of its text, digits too."""
        if kind in NUMBERS:
            number, shown = self._number(wanted), self._number(actual)
            if number is not None and shown is not None:
                return shown == number
        if kind in TEXTS | DATES:
            return norm(wanted).lower() in actual.lower()
        return self._holds(actual, wanted)

    def expect_field(self, name, equals=None, contains=None, matches=None, empty=None, shown=None, *, widget=None):
        """`equals` compares the value by the type of the field: 900 is 900.00 in an amount, not in a code. `shown` compares the characters,
        for a testcase that says how the value is displayed."""
        kind = None
        deadline = time.time() + min(2.0, FIND_S)
        while True:
            w = self.form.widget(name, for_read=True) if widget is None else widget
            actual = norm(self.form.read(name, w))
            if kind is None:                                   # a dialog or a given widget may show a record of another model
                known = widget is None and not w.evaluate("e => !!e.closest('.modal, .o_dialog')")
                kind = self._type_of(name, self.form.row_table) if known else ""
            ok, want = True, ""
            if equals is not None:
                want = f"= {equals!r}"
                if isinstance(equals, (list, tuple)) and "o_field_many2many_tags" in (w.get_attribute("class") or ""):
                    badges = self.visible(".o_tag, .badge:not(.o_tag *)", w, timeout=0)
                    actual = [norm(tag.inner_text()) for tag in badges]
                    ok = sorted(actual) == sorted(norm(label) for label in equals)
                elif isinstance(equals, dt.date) and hasattr(self, "data"):
                    formatted = self.data.format_date(equals, with_time=isinstance(equals, dt.datetime))
                    ok = actual in (norm(formatted), norm(equals))
                else:
                    ok = self._equal(kind, actual, equals)
            elif shown is not None:
                want = f"shown as {shown!r}"
                ok = actual == norm(shown)
            elif contains is not None:
                want = f"contains {contains!r}"
                ok = self._contains(kind, actual, contains)
            elif matches is not None:
                want = f"matches /{matches}/"
                ok = re.search(matches, actual) is not None
            elif empty is not None:
                want = "empty" if empty else "not empty"
                ok = (actual == "") == bool(empty)
            if ok or time.time() >= deadline:
                break
            time.sleep(0.1)
        self.log["observed"].append(actual)
        if not ok:
            impossible_value(self, name, equals)
            self.shot(f"{name}: expected {want}, got {actual!r}", [w], ok=False)
            raise ExpectFailed(f"Field {name}: expected {want}, got {actual!r}", want, actual)
        self._check("field", f"{name} {want or '= ' + repr(actual)} ✓ ({actual})", [w], expected=equals if shown is None else shown)
        return actual

    def expect_text(self, text, within=None):
        """Text visible on screen. within="dialog" is where Odoo shows a message: a dialog first, else a notification (toast);
        the check records which one it was."""
        roots = ([(self.page.locator(".modal .modal-content").last, ""), (self.page.locator(".o_notification"), " (in a notification, not a dialog)")]
                 if within == "dialog" else [(self.scope(), "")])
        end = time.time() + FIND_S
        while time.time() < end:
            for root, where in roots:
                shown = next(_showing(self, root, text), None)
                if shown:
                    self._check("text", f"shows {text!r}{where}", [shown], expected=text if isinstance(text, str) else None)
                    return
            self.page.wait_for_timeout(100)
        screen = self.diagnose()
        instead = [*(screen.get("dialogs") or []), *(screen.get("notifications") or [])]         # what Odoo says, for a reader of the report
        raise ExpectFailed(f"Text {text!r} is not visible", text, " | ".join(map(str, instead)) or "absent")

    def expect_notification(self, contains):
        """A toast, warning dialog or validation message. Odoo hides some after 2-3 s: check right after the action."""
        end = time.time() + FIND_S
        seen = []
        while time.time() < end:
            for sel in (".o_notification", ".modal .modal-content", ".o_form_view .alert, .o_field_invalid"):
                for el in self.visible(sel, self.page, timeout=0):
                    t = norm(el.inner_text())
                    seen.append(t)
                    if self._holds(t, contains):
                        self._check("notification", f"message {contains!r} ✓", [el])
                        return t
            self.page.wait_for_timeout(100)
        raise ExpectFailed(f"No message containing {contains!r}. Visible messages: {seen[-3:] or 'none'}", contains, seen[-3:])

    def expect_count(self, n, *, current_page=False):
        """Check the result total, or just records rendered on the page with current_page=True."""
        self.settle()
        root = self.scope()
        deadline = time.time() + min(2.0, FIND_S)
        while True:
            pager = [] if current_page else self.visible(
                ".o_control_panel .o_pager_counter:not(.o_form_view *, .o_field_x2many *)", root, timeout=0)
            total = None
            if pager:
                text = norm(pager[0].locator("xpath=..").inner_text())
                if re.search(r"/\s*[\d,.\s]+\+", text):
                    raise ToolError("The pager total is approximate. Call o.list.page_range(exact=True) before checking it.",
                                    self.diagnose())
                m = re.search(r"/\s*([\d,.\s]+)", text) or re.search(r"([\d,.]+)\s*$", text)
                total = int(re.sub(r"\D", "", m.group(1))) if m else None
            if total is None:
                total = len(self.visible(RECORDS, root, timeout=0))
            target = pager[:1] or self.visible(RECORD_VIEWS, root, timeout=0)[:1]
            if (target and total == int(n)) or time.time() >= deadline:
                break
            time.sleep(0.1)
        if not target:
            raise ToolError("No list or kanban view is open for a record count.",
                            {**self.diagnose(), "code": "UNSUPPORTED_VIEW"})
        if total != int(n):
            self.shot(f"count: expected {n}, got {total}", target, ok=False)
            raise ExpectFailed(f"Expected {n} records, the screen shows {total}", n, total)
        self._check("count", f"{n} records ✓", target, expected=n)
        return total

    def expect_page(self, first, last, total):
        pager = self.list._pager()
        actual = self.list._page_range(pager)
        expected = (first, last, total)
        if actual != expected:
            self.shot(f"Pager: expected {expected}, got {actual}", [pager], ok=False)
            raise ExpectFailed(f"Expected pager range {expected}, got {actual}", expected, actual)
        self._check("page", f"Page {first}–{last} of {total}", [pager])
        return actual

    def expect_groups(self, counts):
        groups = self.list._groups()
        observed = [(name, count) for name, count, _ in groups]
        if any(observed.count((name, count)) != 1 or sum(label == name for label, _ in observed) != 1
               for name, count in counts.items()):
            self.shot(f"Expected groups {counts}, got {observed}", [header for _, _, header in groups], ok=False)
            raise ExpectFailed(f"Expected groups {counts}, got {observed}", counts, observed)
        self._check("groups", f"Group counts {counts}", [header for name, _, header in groups if name in counts])
        return observed

    def expect_attachments(self, field, names):
        widget, shown = self.form._attachments(field)
        actual = [name for name, _ in shown]
        wanted = sorted(names)
        if sorted(actual) != wanted:
            self.shot(f"{field}: expected attachments {wanted}, got {actual}", [widget], ok=False)
            raise ExpectFailed(f"{field}: expected attachments {wanted}, got {actual}", wanted, actual)
        self._check("attachments", f"{field}: {wanted}", [widget])
        return actual

    def expect_form(self, *, new=None):
        forms = self.visible(VIEWS["form"], self.scope())
        if not forms:
            raise ExpectFailed("No form is visible.", "form", "absent")
        if new is not None:
            actual = self.form.record_id() is None
            if actual != new:
                self.shot("Wrong form record state", forms[:1], ok=False)
                raise ExpectFailed(f"Expected {'a new' if new else 'an existing'} record form.", new, actual)
        self._check("form", "Form visible" if new is None else ("New record form" if new else "Existing record form"), forms[:1])

    def _other_pages(self, root):
        """True when the main pager says records exist beyond the ones on this page (`1-80 / 140`, `1-80 / 1000+`)."""
        pager = self.visible(".o_control_panel .o_pager_counter:not(.o_form_view *, .o_field_x2many *)", root, timeout=0)
        found = re.search(r"([\d,.]+)(?:\s*[-–]\s*([\d,.]+))?\s*/\s*([\d,.]+)", norm(pager[0].locator("xpath=..").inner_text())) if pager else None
        if not found:
            return False
        first, last, total = (int(re.sub(r"\D", "", part or found[1])) for part in found.groups())
        return total > last - first + 1

    def _search_other_pages(self, contains, absent, texts):
        """Search for each record this page does not show. Returns the first text that is still not proved, None when all are."""
        hidden = [c for c in contains if not any(self._holds(t, c) for t in texts)]
        for text in [*hidden, *absent]:
            if not self.list.search_row(text):
                return text
            rows = [r for r in self.list.rows_showing(text) if self._holds(r.inner_text(), text)]
            if not rows:                                       # the search found it only as a piece of a longer number
                self.list.undo_search()
                return text
            if text not in hidden:
                self.shot(f"row {text!r} should be absent", rows, ok=False)
                raise ExpectFailed(f"A row contains {text!r}, which should be absent", "absent", text)
            self._check("rows", f"rows has {text!r} (found by search) ✓", rows[:5])
            self.list.undo_search()
        return None

    def expect_rows(self, contains=(), absent=()):
        root = self.scope()
        deadline = time.time() + min(2.0, FIND_S)
        while True:
            rows = self.visible(RECORDS, root, timeout=FIND_S if contains else 0.5)
            view = [] if rows else self.visible(RECORD_VIEWS, root, timeout=0)
            if not rows and not view:
                raise ToolError("No list or kanban view is open for a record check.",
                                {**self.diagnose(), "code": "UNSUPPORTED_VIEW"})
            texts = [norm(r.inner_text()) for r in rows]
            hits, missing, present = [], None, None
            for c in contains:
                idx = [i for i, t in enumerate(texts) if self._holds(t, c)]
                if not idx:
                    missing = c
                    break
                hits += [rows[i] for i in idx]
            if missing is None:
                for a in absent:
                    if any(self._holds(t, a) for t in texts):
                        present = a
                        break
            if (missing is None and present is None) or time.time() >= deadline:
                break
            time.sleep(0.1)
        if present is None and (missing is not None or absent) and self._other_pages(root):
            wanted = self._search_other_pages(contains, absent, texts)
            if wanted is None:
                return texts
            raise ToolError(f"The list has more pages, so this page does not prove whether {wanted!r} is in it. Search for the record first, then check.",
                            {**self.diagnose(), "code": "MORE_PAGES"})
        if missing is not None:
            raise ExpectFailed(f"No row contains {missing!r}. Rows: {texts[:8]}", missing, texts[:8])
        if present is not None:
            bad = [rows[i] for i, t in enumerate(texts) if self._holds(t, present)]
            self.shot(f"row {present!r} should be absent", bad, ok=False)
            raise ExpectFailed(f"A row contains {present!r}, which should be absent", "absent", present)
        self._check("rows", "rows " + ", ".join([f"has {c!r}" for c in contains] + [f"no {a!r}" for a in absent]) + " ✓",
                    hits[:5] or rows[:1] or view[:1])
        return texts

    def expect_record(self, text, *, exists=True, field="name", filter=None, domain=None):
        """Check on the list of the current screen whether a record is there: from no filter at all, turn on the ready filter `filter` named
        by the testcase, or apply `domain` when the screen has no such filter, search `field` for `text`, wait until Odoo has answered, then
        compare. The list stays searched for the record, except after a domain: leaving developer mode loads the screen again."""
        self._twice(self.list.clear)
        if filter and any(norm(item["label"]) == norm(filter) for item in self.list.search_menu_items("filter")):
            self._twice(lambda: self.list.filter(filter, enabled=True))
        elif domain:
            with self._developer_mode():
                self.list.filter_domain(domain)
                return self._compare_record(text, exists, field, f"domain {domain}")
        elif filter:
            raise ToolError(f"This screen has no ready filter {filter!r}. Give the same condition as domain.", self.diagnose())
        return self._compare_record(text, exists, field, f"filter {filter!r}" if filter else "")

    def _twice(self, prepare):
        """A slow Odoo can miss the first try. `prepare` only sets a state, so doing it again is safe."""
        try:
            prepare()
        except ToolError:
            self.settle(LOAD_S)
            prepare()

    @contextmanager
    def _developer_mode(self):
        """On for the domain editor, then back to what the user sees. A check that failed is reported even when going back fails too."""
        if self.debug_data.mode() == "debug":
            yield
            return
        self.control.debug(True)
        try:
            yield
        except Exception:
            with suppress(ToolError):
                self.control.debug(False)
            raise
        self.control.debug(False)

    def _compare_record(self, text, exists, field, condition):
        self.list.search(field, text)
        self.settle(LOAD_S)
        if not self.page.evaluate(QUIET):
            raise ToolError(f"Odoo is still loading the list {LOAD_S:.0f} seconds after searching for {text!r}.", self.diagnose())
        rows = [r for r in self.list.rows_showing(text, timeout=1 if exists else 0) if self._holds(r.inner_text(), text)]
        if not rows and self._other_pages(self.scope()):
            raise ToolError(f"The search for {text!r} still leaves several pages and none of the rows shown has it: use a longer text.", self.diagnose())
        actual = "present" if rows else "absent"
        detail = f"record {text!r} is {actual}" + (f" with {condition}" if condition else "")
        pictured = rows[:5] or self.visible(RECORD_VIEWS, self.scope(), timeout=0)[:1]
        if bool(rows) != exists:
            self.shot(detail, pictured, ok=False)
            raise ExpectFailed(detail, "present" if exists else "absent", actual)
        self._check("record", detail, pictured)
        return actual

    def expect_line(self, table, *, row=None, **fields):
        from .lines import CARDS, ROWS
        if not fields:
            raise ToolError("expect_line needs at least one column and expected value.")
        widget = self.form.lines._field(table)
        kanban = self.form.lines._kind(widget) == "kanban"
        rows = widget.locator(CARDS if kanban else ROWS)
        count = rows.count()
        if kanban and row is None and count > 1:
            raise ToolError(f"{table!r} shows {count} cards. Specify the card index or check the visible card text.", self.diagnose())
        if (row is None and count != 1) or (row is not None and not 0 <= row < count):
            wanted = "one row" if row is None else f"row index {row}"
            self.shot(f"{table}: expected {wanted}, found {count} rows", [widget], ok=False)
            raise ExpectFailed(f"{table}: expected {wanted}, found {count} rows", wanted, count)
        line = rows.nth(0 if row is None else row)
        observed, targets = {}, []
        for field, expected in fields.items():
            selector = (f".o_field_widget[name='{field}']:visible" if kanban
                        else f"td[name='{field}']:visible")
            cell = line.locator(selector)
            if not kanban and field == "name" and cell.count() == 0:
                from .embedded_controls import DESCRIPTION_ROW, LINE_DESCRIPTION, PRODUCT_DESCRIPTION

                if line.evaluate("(row, selector) => row.matches(selector)", DESCRIPTION_ROW):
                    cell = line.locator(f"{LINE_DESCRIPTION}:visible")
                else:
                    cell = line.locator(PRODUCT_DESCRIPTION)
            if cell.count() != 1:
                if kanban:
                    raise ToolError(f"The {table!r} kanban card does not render {field!r} as a named field: its template shows "
                                    f"plain text. Check the card with o.form.lines.cards({table!r}) or "
                                    f"o.expect_field({table!r}, contains=...).", self.diagnose())
                if cell.count() == 0:
                    missing_column(self, table, field)
                raise ToolError(f"Table {table!r} does not show a unique column {field!r}.", self.diagnose())
            actual = norm(cell.evaluate(CELL_VALUE))
            targets.append(cell)
            observed[field] = actual
            if not self._equal(self._type_of(field, table), actual, expected):
                position = f" row {row + 1}" if row is not None else ""
                detail = f"{table}{position}.{field}: expected {expected!r}, got {actual!r}"
                self.shot(detail, [cell], ok=False)
                raise ExpectFailed(detail, expected, actual)
        position = f" row {row + 1}" if row is not None else ""
        self._check("line", f"{table}{position}: {observed}", targets)
        return observed

    def expect_absent(self, button=None, text=None, field=None):
        """A control or text that must not be visible (permissions, state). The frame is its parent area."""
        if button:
            found = self.visible(self._button_selector(button), self.scope(), timeout=0.5)
        elif field:
            found = self.visible(f".o_field_widget[name='{field}']", self.scope(), timeout=0.5)
        else:
            found = list(_showing(self, self.page, text))
        what = button or field or text
        if found:
            self.shot(f"{what!r} is visible", found[:5], ok=False)
            raise ExpectFailed(f"{what!r} is visible but should not be", "absent", "visible")
        area = self.visible(".o_form_statusbar, .o_control_panel, .o_form_view, .o_content", self.page, timeout=0)[:1]
        self._check("absent", f"{what!r} not visible ✓", area)

    def expect_visible(self, button=None, field=None, *, view=None):
        if view is not None and view not in VIEWS:
            raise ToolError(f"Unknown view {view!r}. Use one of {', '.join(VIEWS)}.")
        sel = VIEWS[view] if view else self._button_selector(button) if button else f".o_field_widget[name='{field}']"
        what = view or button or field
        # A view stays on screen behind a dialog (a validation error, a confirm), so look for it on the page, not inside the dialog.
        found = self.visible(sel, self.page if view in PAGE_VIEWS else self.scope())
        if not found:
            if field and self.visible(VIEWS["records"], self.scope(), timeout=0):
                raise ToolError(f"{field!r} checks a form widget on a records view. Use expect_visible(view='records') to check the view.", self.diagnose())
            raise ExpectFailed(f"{what!r} is not visible", "visible", "absent")
        self._check("visible", f"{what!r} visible ✓", found[:1])
