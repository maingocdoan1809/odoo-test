"""`Odoo`: one signed-in browser page for one case, with steps, evidence, waits and checks.

Errors tell the runner what happened:
- ToolError: the script could not do something (no such field, field read-only now, no unique row...). The agent fixes the script.
- ExpectFailed: the application showed something other than the approved expectation. That is a FAIL of the app.
- Blocked: a precondition outside the script is missing (no data to pick, environment without PgAdmin...)."""
import hashlib
import re
import time
from contextlib import contextmanager
from pathlib import Path

from .. import OqaError
from ..odoo import meta
from . import js

VIEWPORT = {"width": 1920, "height": 1080}
SETTLE_S = 3.0          # max wait for Odoo to go quiet; then we act anyway and the next check decides
FIND_S = 3.0            # max wait for an element that should be there


class ToolError(OqaError):
    def __init__(self, message, diagnosis=None):
        super().__init__(message)
        self.diagnosis = diagnosis or {}


class ExpectFailed(OqaError):
    def __init__(self, message, expected=None, actual=None):
        super().__init__(message)
        self.expected, self.actual = expected, actual


class Blocked(OqaError):
    pass


def norm(text):
    return re.sub(r"\s+", " ", str(text if text is not None else "")).strip()


class Odoo:
    def __init__(self, page, rpc, *, evidence_dir, case="", under_test=(), sitemap_screens=None):
        self.page, self.rpc = page, rpc
        self.evidence_dir = Path(evidence_dir)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.case = case
        self.under_test = {(m, op) for m, op in under_test}
        self.screens = sitemap_screens or {}           # xmlid -> parsed screen (meta.screen)
        self.log = {"steps": [], "setup": [], "rpc_writes": [], "observed": []}
        self.current = None
        self.in_setup = False
        self.model = None                              # model of the screen on display
        self._shot_hashes = set()
        from .listview import ListView
        from .widgets import Form
        self.form, self.list = Form(self), ListView(self)
        self._pg = None
        page.add_init_script(js.PENDING_HOOK)
        try:
            page.evaluate(js.PENDING_HOOK)
        except Exception:
            pass

    # ------------------------------------------------------------------ structure
    @contextmanager
    def setup(self):
        """Preparation the testcase does not check: RPC writes are allowed here only, and never on what the case tests."""
        if self.log["steps"]:
            raise ToolError("o.setup() must come before step 1.")
        self.in_setup = True
        try:
            yield
        finally:
            self.in_setup = False

    @contextmanager
    def step(self, n, title=""):
        rec = {"n": n, "title": title, "status": "RUNNING", "evidence": [], "checks": [], "started": time.time()}
        self.log["steps"].append(rec)
        self.current = rec
        try:
            yield rec
        except ExpectFailed as e:
            rec.update(status="FAIL", error=str(e))
            self.shot("FAIL: " + str(e)[:120], ok=False)
            raise
        except Blocked as e:
            rec.update(status="BLOCKED", error=str(e))
            raise
        except Exception as e:
            rec.update(status="ERROR", error=str(e), diagnosis=getattr(e, "diagnosis", None) or self.diagnose())
            self.shot("ERROR: " + str(e)[:120], ok=False)
            raise
        else:
            if not rec["checks"]:
                rec.update(status="ERROR", error=f"Step {n} has no check: add an o.expect_* call that proves its expected result.")
                raise ToolError(rec["error"])
            rec["status"] = "PASS"
        finally:
            rec["seconds"] = round(time.time() - rec["started"], 2)
            self.current = None

    # ------------------------------------------------------------------ waiting and looking
    def settle(self, timeout=SETTLE_S):
        try:
            self.page.wait_for_function(js.QUIET, timeout=timeout * 1000, polling=100)
        except Exception:
            pass

    def diagnose(self):
        try:
            return self.page.evaluate(js.SNAPSHOT)
        except Exception as e:
            return {"error": str(e)}

    def scope(self):
        """The top dialog when one is open, else the page."""
        modal = self.page.locator(".modal:visible .modal-content")
        return modal.last if modal.count() else self.page

    def visible(self, selector, root=None, timeout=FIND_S):
        """Visible matches of a selector, waiting up to `timeout` for at least one."""
        root = root or self.scope()
        loc = root.locator(selector)
        end = time.time() + timeout
        while True:
            items = [loc.nth(i) for i in range(loc.count()) if loc.nth(i).is_visible()]
            if items or time.time() > end:
                return items
            self.page.wait_for_timeout(100)

    def shot(self, caption, targets=(), ok=True):
        """Screenshot with the targets outlined. Identical pictures are kept once."""
        handles = []
        for t in targets:
            try:
                handles.append(t.element_handle(timeout=1000))
            except Exception:
                pass
        handles = [h for h in handles if h]
        if handles:
            try:
                handles[0].evaluate("e => e.scrollIntoView({block: 'center', inline: 'nearest'})")
                self.page.wait_for_timeout(120)
            except Exception:
                pass
            self.page.evaluate(js.HIGHLIGHT, handles)
        try:
            data = self.page.screenshot(type="png")
        finally:
            if handles:
                try:
                    self.page.evaluate(js.UNHIGHLIGHT, handles)
                except Exception:
                    pass
        digest = hashlib.sha1(data).hexdigest()
        if digest in self._shot_hashes:
            return None
        self._shot_hashes.add(digest)
        n = self.current["n"] if self.current else 0
        path = self.evidence_dir / f"s{n:02d}_{len(self._shot_hashes):03d}.png"
        path.write_bytes(data)
        item = {"path": str(path), "caption": caption, "ok": ok, "framed": bool(handles)}
        if self.current is not None:
            self.current["evidence"].append(item)
        return item

    def _check(self, kind, detail, targets=()):
        if self.current is None:
            raise ToolError("Checks belong inside a step: with o.step(n, title): ...")
        self.current["checks"].append({"kind": kind, "detail": detail})
        self.shot(detail, targets)

    # ------------------------------------------------------------------ navigation
    def _action_url(self, action_id, res_id=None):
        if self.rpc.major >= 18 or (self.rpc.major == 17 and str(self.rpc.version[1]) >= "2"):
            return f"/odoo/action-{action_id}" + (f"/{res_id}" if res_id else "")
        return f"/web#action={action_id}" + (f"&id={res_id}&view_type=form" if res_id else "")

    def open(self, xmlid, record=None):
        """Open a window action by XML ID (action numbers differ between databases). record: id to open in form."""
        try:
            action = self.rpc.action(xmlid)
        except OqaError as e:
            raise ToolError(str(e))
        self.model = action.get("res_model")
        self.page.goto(self.rpc.url + self._action_url(action["id"], record), wait_until="domcontentloaded")
        self._wait_view()
        return self

    def goto_record(self, model, record_id, action=None):
        if action:
            return self.open(action, record_id)
        self.model = model
        self.page.goto(f"{self.rpc.url}/web#model={model}&id={record_id}&view_type=form", wait_until="domcontentloaded")
        self._wait_view(".o_form_view")
        return self

    def _wait_view(self, selector=".o_view_controller, .o_form_view, .o_list_view, .o_kanban_view, .o_action"):
        try:
            self.page.wait_for_selector(selector, state="visible", timeout=20000)
        except Exception as e:
            raise ToolError(f"The screen did not open ({selector}).", self.diagnose()) from e
        self.settle()
        self._sync_model()

    def _sync_model(self):
        """Which model is on screen, from the URL (/odoo/action-12, /odoo/m.model, #action=12, #model=x): menus and breadcrumbs change it."""
        url = self.page.url
        m = re.search(r"[#&]model=([\w.]+)", url)
        if m:
            self.model = m.group(1)
            return
        ids = re.findall(r"action-(\d+)", url) or re.findall(r"[#&]action=(\d+)", url)
        if ids:
            try:
                rows = self.rpc.call("ir.actions.act_window", "read", [[int(ids[-1])]], {"fields": ["res_model"]})
                if rows and rows[0].get("res_model"):
                    self.model = rows[0]["res_model"]
                    return
            except Exception:
                pass
        m = re.search(r"/odoo/(?:[\w-]+/)*([a-z_]+\.[\w.]+)(?:/|$)", url)
        if m:
            self.model = m.group(1)

    def menu(self, path):
        """Click through menus by visible labels: 'Sales / Orders / Quotations'. Use when the testcase checks the menu path itself."""
        parts = [p.strip() for p in path.split("/") if p.strip()]
        self.page.locator(".o_navbar_apps_menu button, .o_menu_toggle").first.click()
        self.page.locator(".o_app, .dropdown-item.o_app").filter(has_text=re.compile(r"^\s*" + re.escape(parts[0]) + r"\s*$")).first.click()
        self.settle()
        for label in parts[1:]:
            item = self.page.locator(".o_menu_sections .dropdown-toggle, .o_menu_sections a, .o_menu_sections .dropdown-item, .o_menu_sections button").filter(
                has_text=re.compile(r"^\s*" + re.escape(label) + r"\s*$"))
            if not item.count():
                raise ToolError(f"Menu {label!r} not found under {path!r}.", self.diagnose())
            item.first.click()
            self.settle()
        self._wait_view()

    def back(self):
        """Breadcrumb back to the previous screen (e.g. from a saved form to its list)."""
        crumbs = self.visible(".o_breadcrumb .breadcrumb-item a, .o_breadcrumb a", self.page, timeout=1)
        if not crumbs:
            raise ToolError("No breadcrumb to go back to.", self.diagnose())
        crumbs[-1].click()
        self._wait_view()

    # ------------------------------------------------------------------ buttons
    def new(self):
        btn = self.visible(".o_list_button_add, .o-kanban-button-new, .o_form_button_create", self.page)
        if not btn:
            raise ToolError("No New button on this screen.", self.diagnose())
        self.shot("New", btn[:1])
        btn[0].click()
        self._wait_view(".o_form_view")

    def click(self, name=None, label=None, confirm=None):
        """A button by its technical name (preferred) or its exact label. Exactly one visible match is required.
        confirm=True accepts the confirmation dialog that follows, False cancels it."""
        root = self.scope()
        if name:
            found = self.visible(f"button[name='{name}']", root)
        else:
            found = [b for b in self.visible("button, a.btn, .dropdown-item", root) if norm(b.inner_text()) == norm(label)]
        if not found:
            hint = self.diagnose()
            reason = ""
            form = self._form_meta()
            if form and name:
                b = next((b for b in form["buttons"] if b["name"] == name), None)
                if b and b.get("invisible"):
                    reason = f" It is hidden when `{b['invisible']}`."
            raise ToolError(f"Button {name or label!r} is not visible here.{reason}", hint)
        if len(found) > 1:
            raise ToolError(f"{len(found)} visible buttons match {name or label!r}: scope the step (dialog, record) first.", self.diagnose())
        self.shot(f"Click {label or name}", found)
        found[0].click()
        self.settle()
        if confirm is not None:
            dlg = self.visible(".modal .modal-footer button", self.page, timeout=2)
            if not dlg:
                raise ToolError("No confirmation dialog appeared.", self.diagnose())
            self.shot("Confirm dialog", [self.page.locator(".modal .modal-content").last])
            self.page.locator(".modal .modal-footer button" + (".btn-primary" if confirm else ":not(.btn-primary)")).last.click()
            self.settle()

    def action_menu(self, label):
        """The gear/Actions menu of a list or form (Archive, Delete, Duplicate, Export...)."""
        toggler = self.visible(".o_cp_action_menus button.dropdown-toggle, .o_cp_action_menus .dropdown-toggle", self.page)
        if not toggler:
            raise ToolError("No Actions menu on this screen (in a list, select rows first).", self.diagnose())
        toggler[0].click()
        item = [i for i in self.visible(".o-dropdown--menu .dropdown-item, .dropdown-menu .dropdown-item", self.page) if norm(i.inner_text()) == norm(label)]
        if not item:
            raise ToolError(f"Actions menu has no {label!r}.", self.diagnose())
        self.shot(f"Actions > {label}", item[:1])
        item[0].click()
        self.settle()

    def _form_meta(self):
        for scr in self.screens.values():
            if scr.get("model") == self.model and scr["views"].get("form"):
                return scr["views"]["form"]
        return None

    # ------------------------------------------------------------------ checks (all on the UI)
    def _field(self, name):
        return self.form.widget(name, for_read=True)

    def expect_field(self, name, equals=None, contains=None, matches=None, empty=None):
        w = self._field(name)
        actual = norm(self.form.read(name, w))
        self.log["observed"].append(actual)
        ok, want = True, ""
        if equals is not None:
            want = f"= {equals!r}"
            ok = actual == norm(equals) or (_num(actual) is not None and _num(actual) == _num(equals))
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
        """Visible text somewhere on the page (or inside the dialog when within='dialog')."""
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
        pager = self.visible(".o_pager_counter, .o_pager_value", self.page, timeout=1)
        total = None
        if pager:
            text = norm(pager[0].locator("xpath=..").inner_text())
            m = re.search(r"/\s*([\d,.\s]+)", text) or re.search(r"([\d,.]+)\s*$", text)
            total = int(re.sub(r"\D", "", m.group(1))) if m else None
        if total is None:
            total = len(self.visible(".o_data_row, .o_kanban_record:not(.o_kanban_ghost)", self.page, timeout=1))
        target = pager[:1] or self.visible(".o_list_view, .o_kanban_view", self.page, timeout=0)[:1]
        if total != int(n):
            self.shot(f"count: expected {n}, got {total}", target, ok=False)
            raise ExpectFailed(f"Expected {n} records, the screen shows {total}", n, total)
        self._check("count", f"{n} records ✓", target)
        return total

    def expect_rows(self, contains=(), absent=()):
        rows = self.visible(".o_data_row", self.page, timeout=FIND_S if contains else 0.5)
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
                    hits[:5] or self.visible(".o_list_view, .o_kanban_view", self.page, timeout=0)[:1])
        return texts

    def expect_absent(self, button=None, text=None, field=None):
        """A control or text that must not be visible (permissions, state). The frame is its parent area."""
        if button:
            found = self.visible(f"button[name='{button}']", self.page, timeout=0.5)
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

    def expect_visible(self, button=None, field=None):
        sel = f"button[name='{button}']" if button else f".o_field_widget[name='{field}']"
        found = self.visible(sel, self.page)
        if not found:
            raise ExpectFailed(f"{button or field!r} is not visible", "visible", "absent")
        self._check("visible", f"{button or field!r} visible ✓", found[:1])

    # ------------------------------------------------------------------ PgAdmin
    @property
    def pgadmin(self):
        if self._pg is None:
            from .pgadmin import PgAdminStep
            self._pg = PgAdminStep(self)
        return self._pg


def _num(text):
    try:
        return float(str(text).replace(",", "").replace(" ", ""))
    except ValueError:
        return None


__all__ = ["Odoo", "ToolError", "ExpectFailed", "Blocked", "meta"]
