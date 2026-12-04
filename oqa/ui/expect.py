"""expect_*: every check reads the screen and takes the evidence picture (PLAN.md §4b: no check ever reads RPC)."""
import re
import time

from .errors import ExpectFailed, ToolError, _num, norm
from .js import CELL_VALUE, IMPORT_PREVIEW, IMPORT_READY, RECORDS, RECORD_VIEWS, TOP_LEVEL

FIND_S = 3.0
VIEWS = {"form": ".o_form_view", "records": RECORD_VIEWS, "import_screen": IMPORT_READY, "import": IMPORT_PREVIEW}
VIEWS.update({mode: f".o_{mode}_view{TOP_LEVEL}" for mode in ("list", "kanban", "calendar", "graph", "pivot", "activity")})


class Expects:
    def _number(self, value):
        return self.data._parse_number(value) if hasattr(self, "data") else _num(value, monetary=True)

    def expect_field(self, name, equals=None, contains=None, matches=None, empty=None):
        w = self.form.widget(name, for_read=True)
        actual = norm(self.form.read(name, w))
        self.log["observed"].append(actual)
        ok, want = True, ""
        if equals is not None:
            want = f"= {equals!r}"
            amount = self._number(actual) if type(equals) in (int, float) else _num(actual)
            ok = actual == norm(equals) or (amount is not None and amount == _num(equals))
        elif contains is not None:
            want = f"contains {contains!r}"
            ok = norm(contains).lower() in actual.lower()
        elif matches is not None:
            want = f"matches /{matches}/"
            ok = re.search(matches, actual) is not None
        elif empty is not None:
            want = "empty" if empty else "not empty"
            ok = (actual == "") == bool(empty)
        if not ok:
            self.shot(f"{name}: expected {want}, got {actual!r}", [w], ok=False)
            raise ExpectFailed(f"Field {name}: expected {want}, got {actual!r}", want, actual)
        self._check("field", f"{name} {want or '= ' + repr(actual)} ✓ ({actual})", [w])
        return actual

    def expect_text(self, text, within=None):
        root = self.page.locator(".modal .modal-content").last if within == "dialog" else self.scope()
        end = time.time() + FIND_S
        while time.time() < end:
            loc = root.get_by_text(text, exact=False)
            vis = [loc.nth(i) for i in range(min(loc.count(), 10)) if loc.nth(i).is_visible()]
            if vis:
                self._check("text", f"shows {text!r}", vis[:1])
                return
            self.page.wait_for_timeout(100)
        raise ExpectFailed(f"Text {text!r} is not visible", text, self.diagnose())

    def expect_notification(self, contains):
        """A toast, warning dialog or validation message. Odoo hides some after 2-3 s: check right after the action."""
        end = time.time() + FIND_S
        seen = []
        while time.time() < end:
            for sel in (".o_notification", ".modal .modal-content", ".o_form_view .alert, .o_field_invalid"):
                for el in self.visible(sel, self.page, timeout=0):
                    t = norm(el.inner_text())
                    seen.append(t)
                    if norm(contains).lower() in t.lower():
                        self._check("notification", f"message {contains!r} ✓", [el])
                        return t
            self.page.wait_for_timeout(100)
        raise ExpectFailed(f"No message containing {contains!r}. Visible messages: {seen[-3:] or 'none'}", contains, seen[-3:])

    def expect_count(self, n):
        """Number of records the current list/kanban shows in total (pager), or rows when there is no pager."""
        self.settle()
        root = self.scope()
        pager = self.visible(".o_control_panel .o_pager_counter:not(.o_form_view *, .o_field_x2many *)", root, timeout=1)
        total = None
        if pager:
            text = norm(pager[0].locator("xpath=..").inner_text())
            if re.search(r"/\s*[\d,.\s]+\+", text):
                raise ToolError("The pager total is approximate. Call o.list.page_range(exact=True) before checking it.",
                                self.diagnose())
            m = re.search(r"/\s*([\d,.\s]+)", text) or re.search(r"([\d,.]+)\s*$", text)
            total = int(re.sub(r"\D", "", m.group(1))) if m else None
        if total is None:
            total = len(self.visible(RECORDS, root, timeout=1))
        target = pager[:1] or self.visible(RECORD_VIEWS, root, timeout=0)[:1]
        if not target:
            raise ToolError("No list or kanban view is open for a record count.", self.diagnose())
        if total != int(n):
            self.shot(f"count: expected {n}, got {total}", target, ok=False)
            raise ExpectFailed(f"Expected {n} records, the screen shows {total}", n, total)
        self._check("count", f"{n} records ✓", target)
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

    def expect_rows(self, contains=(), absent=()):
        root = self.scope()
        rows = self.visible(RECORDS, root, timeout=FIND_S if contains else 0.5)
        view = [] if rows else self.visible(RECORD_VIEWS, root, timeout=0)
        if not rows and not view:
            raise ToolError("No list or kanban view is open for a record check.", self.diagnose())
        texts = [norm(r.inner_text()) for r in rows]
        hits = []
        for c in contains:
            idx = [i for i, t in enumerate(texts) if norm(c).lower() in t.lower()]
            if not idx:
                raise ExpectFailed(f"No row contains {c!r}. Rows: {texts[:8]}", c, texts[:8])
            hits += [rows[i] for i in idx]
        for a in absent:
            if any(norm(a).lower() in t.lower() for t in texts):
                bad = [rows[i] for i, t in enumerate(texts) if norm(a).lower() in t.lower()]
                self.shot(f"row {a!r} should be absent", bad, ok=False)
                raise ExpectFailed(f"A row contains {a!r}, which should be absent", "absent", a)
        self._check("rows", "rows " + ", ".join([f"has {c!r}" for c in contains] + [f"no {a!r}" for a in absent]) + " ✓",
                    hits[:5] or rows[:1] or view[:1])
        return texts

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
            if cell.count() != 1:
                if kanban:
                    raise ToolError(f"The {table!r} kanban card does not render {field!r} as a named field: its template shows "
                                    f"plain text. Check the card with o.form.lines.cards({table!r}) or "
                                    f"o.expect_field({table!r}, contains=...).", self.diagnose())
                raise ToolError(f"Table {table!r} does not show a unique column {field!r}.", self.diagnose())
            actual = norm(cell.evaluate(CELL_VALUE))
            targets.append(cell)
            observed[field] = actual
            equal_number = type(expected) in (int, float) and self._number(actual) == expected
            if actual != norm(expected) and not equal_number:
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
            found = self.visible(f".o_field_widget[name='{field}']", self.page, timeout=0.5)
        else:
            loc = self.page.get_by_text(text, exact=False)
            found = [loc.nth(i) for i in range(min(loc.count(), 5)) if loc.nth(i).is_visible()]
        what = button or field or text
        if found:
            self.shot(f"{what!r} is visible", found, ok=False)
            raise ExpectFailed(f"{what!r} is visible but should not be", "absent", "visible")
        area = self.visible(".o_form_statusbar, .o_control_panel, .o_form_view, .o_content", self.page, timeout=0)[:1]
        self._check("absent", f"{what!r} not visible ✓", area)

    def expect_visible(self, button=None, field=None, *, view=None):
        if view is not None and view not in VIEWS:
            raise ToolError(f"Unknown view {view!r}. Use one of {', '.join(VIEWS)}.")
        sel = VIEWS[view] if view else self._button_selector(button) if button else f".o_field_widget[name='{field}']"
        what = view or button or field
        found = self.visible(sel, self.scope())
        if not found:
            if field and self.visible(VIEWS["records"], self.scope(), timeout=0):
                raise ToolError(f"{field!r} checks a form widget on a records view. Use expect_visible(view='records') to check the view.", self.diagnose())
            raise ExpectFailed(f"{what!r} is not visible", "visible", "absent")
        self._check("visible", f"{what!r} visible ✓", found[:1])
