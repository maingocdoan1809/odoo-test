"""One signed-in Odoo browser page with step tracking, evidence and UI actions."""
import hashlib
import re
import time
from contextlib import contextmanager
from pathlib import Path

from .. import OqaError
from ..odoo import meta
from . import js
from .errors import Blocked, ExpectFailed, ToolError, _num, norm  # noqa: F401 - re-exported
from .expect import Expects, FIND_S

VIEWPORT = {"width": 1920, "height": 1080}
SETTLE_S = 3.0          # max wait for Odoo to go quiet; then we act anyway and the next check decides


class Odoo(Expects):
    def __init__(self, page, rpc, *, evidence_dir, case="", under_test=(), setup_allowed=None, sitemap_screens=None):
        self.page, self.rpc = page, rpc
        self.evidence_dir = Path(evidence_dir)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.case = case
        self.under_test = {(m, op) for m, op in under_test}
        self.setup_allowed = None if setup_allowed is None else {tuple(entry) for entry in setup_allowed}
        self.screens = sitemap_screens or {}           # xmlid -> parsed screen (meta.screen)
        self.log = {"steps": [], "rpc_writes": [], "observed": []}
        self.current = None
        self.in_setup = False
        self.model = None                              # model of the screen on display
        self.action_xmlid = None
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

    def observe(self):
        """Read the active browser page and its accessibility tree for a repair investigation."""
        page = self.diagnose()
        try:
            page["accessibility"] = self.page.locator("body").aria_snapshot(timeout=1000)[:9000]
        except Exception:
            pass
        self.log["observed"].append("LIVE_BROWSER " + str(page.get("url", "")) + " " + str(page.get("title", "")))
        return page

    def explore_click(self, label):
        """Click one currently visible control by exact accessible label, then return the new live observation."""
        want = norm(label).casefold()
        controls = self.visible("button, a, [role=button], [role=tab], [role=menuitem]", self.scope(), timeout=0)
        found = [c for c in controls if norm(c.get_attribute("aria-label") or c.get_attribute("title") or c.inner_text()).casefold() == want
                 and c.get_attribute("aria-disabled") != "true"]
        if len(found) != 1:
            labels = [norm(c.get_attribute("aria-label") or c.get_attribute("title") or c.inner_text()) for c in controls[:30]]
            raise ToolError(f"Browser exploration found {len(found)} visible controls named {label!r}. Available: {labels}", self.diagnose())
        self.shot(f"Explore {label}", found)
        self._click_target(found[0])
        self.settle()
        return self.observe()

    def scope(self):
        modal = self.page.locator(".modal:visible .modal-content")
        return modal.last if modal.count() else self.page

    def visible(self, selector, root=None, timeout=FIND_S):
        from playwright.sync_api import TimeoutError as BrowserTimeout

        root = root or self.scope()
        loc = root.locator(f":is({selector}):visible")
        if timeout > 0:
            try:
                loc.first.wait_for(state="visible", timeout=timeout * 1000)
            except BrowserTimeout:
                return []
        return loc.all()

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
        self.action_xmlid = xmlid
        self.page.goto(self.rpc.url + self._action_url(action["id"], record), wait_until="domcontentloaded")
        self._wait_view()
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
            action_id = int(ids[-1])
            known = next((spec["xmlid"] for spec in self.screens.values() if spec.get("action_id") == action_id), None)
            if known or self.screens.get(self.action_xmlid, {}).get("action_id", action_id) != action_id:
                self.action_xmlid = known
            try:
                rows = self.rpc.call("ir.actions.act_window", "read", [[action_id]], {"fields": ["res_model"]})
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
        self.action_xmlid = None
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
        crumbs = self.visible(".o_breadcrumb .breadcrumb-item a, .o_breadcrumb a", self.page, timeout=1)
        if not crumbs:
            raise ToolError("No breadcrumb to go back to.", self.diagnose())
        self._click_target(crumbs[-1])
        self._wait_view()

    def form_fixture(self):
        rid = self.form.record_id()
        if self.setup_allowed is not None and self.model and rid is not None:
            self.data.require_created(self.model, [rid], allow_generated=True)
        return self.model, rid

    def remember_saved_fixture(self, before, *, copied_since=None):
        model, old_id = before
        rid = self.form.record_id()
        if self.setup_allowed is not None and model and rid is not None and self.model == model and rid != old_id:
            if old_id is not None and (not copied_since or not self.rpc.search_read(model, [
                ("id", "=", rid), ("create_uid", "=", self.rpc.uid), ("create_date", ">=", copied_since),
            ], ["id"], limit=1)):
                return
            self.data._remember_created(model, [rid])

    def _click_target(self, target):
        tooltip = self.page.locator(".o-tooltip:visible")
        if tooltip.count():
            self.page.mouse.move(0, 0)
            tooltip.first.wait_for(state="hidden", timeout=1500)
        target.click(timeout=3000)

    def new(self):
        btn = self.visible(".o_list_button_add, .o-kanban-button-new, .o_form_button_create", self.page)
        if not btn:
            raise ToolError("No New button on this screen.", self.diagnose())
        self.shot("New", btn[:1])
        btn[0].click()
        self._wait_view(".o_form_view")

    def click(self, name=None, label=None, confirm=None):
        """A button or tab by its technical name (preferred) or its exact label. Exactly one visible match is required.
        `name` also accepts the action XML ID shown by the sitemap for an `type="action"` button.
        confirm=True accepts the confirmation dialog that follows, False cancels it."""
        root = self.scope()
        if name:
            found = self.visible(f"button[name='{name}'], [role=tab][name='{name}']", root)
            if not found and "." in name:
                action_id = self._action_id(name)
                if action_id:
                    found = self.visible(f"button[name='{action_id}'], [role=tab][name='{action_id}']", root)
        else:
            found = [b for b in self.visible("button, a.btn, .dropdown-item, [role=tab]", root)
                     if norm(b.inner_text() or b.get_attribute("aria-label")) == norm(label)]
        if not found:
            if label and norm(label).casefold() in {"import", "import records", "nhập", "nhập bản ghi", "インポート"}:
                self.list.open_import()
                return
            hint = self.diagnose()
            reason = ""
            form = self._form_meta()
            if form and name:
                b = next((b for b in form["buttons"] if b["name"] == name or b.get("action") == name), None)
                if b and b.get("invisible"):
                    detail = meta.why({"name": name, "invisible": b["invisible"], "readonly": False},
                                      self._expr_values(b["invisible"]))
                    condition = detail or f"{name} is hidden when `{b['invisible']}`"
                    reason = f" Live view condition: {condition}."
            shown = [x for x in (hint.get("controls") or []) if not x.get("disabled")]
            if shown:
                reason += " Currently visible controls: " + ", ".join(
                    f"{x.get('name') or x.get('role') or x.get('tag')} {x.get('label')!r}" for x in shown[:20]) + "."
            raise ToolError(f"Button {name or label!r} is not visible here.{reason}", hint)
        if len(found) > 1:
            raise ToolError(f"{len(found)} visible buttons match {name or label!r}: scope the step (dialog, record) first.", self.diagnose())
        self.shot(f"Click {label or name}", found)
        self._click_target(found[0])
        self.settle()
        if confirm is not None:
            self._answer_dialog(confirm)

    def _action_id(self, xmlid):
        """Database id of a window action XML ID, or None when the name is not an XML ID."""
        try:
            return self.rpc.action(xmlid)["id"]
        except (OqaError, KeyError, TypeError):
            return None

    def _answer_dialog(self, confirm, *, required=True):
        dialogs = self.visible(".modal .modal-content", self.page, timeout=2)
        if not dialogs:
            if required:
                raise ToolError("No confirmation dialog appeared.", self.diagnose())
            return
        selector = ".modal-footer button" + (".btn-primary" if confirm else ":not(.btn-primary)")
        buttons = self.visible(selector, dialogs[-1], timeout=0)
        if len(buttons) != 1:
            raise ToolError("The dialog has no unique confirmation button. Choose the intended button by name or label.", self.diagnose())
        self.shot("Confirm dialog" if confirm else "Dismiss dialog", buttons)
        buttons[0].click()
        self.settle()

    def _open_actions(self):
        toggler = self.visible(".o_cp_action_menus button.dropdown-toggle, .o_cp_action_menus .dropdown-toggle", self.page)
        if not toggler:
            raise ToolError("No Actions menu on this screen (in a list, select rows first).", self.diagnose())
        toggler[0].click()

    def action_menu(self, label, *, confirm=None):
        """Choose an Actions item. With confirm=True or False, answer a confirmation dialog if one appears."""
        self._open_actions()
        item = [i for i in self.visible(".o-dropdown--menu .dropdown-item, .dropdown-menu .dropdown-item", self.page) if norm(i.inner_text()) == norm(label)]
        if len(item) != 1:
            raise ToolError(f"Actions menu has {len(item)} items matching {label!r}; need exactly one.", self.diagnose())
        original = self.form_fixture() if item[0].locator(".fa-clone").count() == 1 else None
        self.shot(f"Actions > {label}", item)
        copied_since = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()) if original else None
        item[0].click()
        self.settle()
        if original and original[1] is not None:
            self.remember_saved_fixture(original, copied_since=copied_since)
        if confirm is not None:
            self._answer_dialog(confirm, required=False)

    def _form_meta(self):
        """Parsed form view of the screen on display; loaded on demand when the plan did not list the screen."""
        spec = self.screens.get(self.action_xmlid) if self.action_xmlid else None
        if spec and spec.get("model") == self.model and spec.get("views", {}).get("form"):
            return spec["views"]["form"]
        for scr in self.screens.values():
            if scr.get("model") == self.model and scr.get("views", {}).get("form"):
                return scr["views"]["form"]
        if not self.action_xmlid or not self.model:
            return None
        try:
            spec = meta.screen(self.rpc, self.action_xmlid)
        except Exception:
            return None
        self.screens[self.action_xmlid] = spec
        return spec["views"].get("form") if spec.get("model") == self.model else None

    def _expr_values(self, expr):
        """Form values plus the saved record's fields the expression needs (read-only, for diagnosis only)."""
        try:
            values = self.form.values()
        except Exception:
            values = {}
        rpc = getattr(self, "rpc", None)
        model = getattr(self, "model", None)
        if not expr or rpc is None or not model:
            return values
        try:
            info = rpc.fields(model)
        except Exception:
            return values
        names = [n for n in dict.fromkeys(re.findall(r"[A-Za-z_]\w*", str(expr))) if n in info and n not in values]
        record = self.form.record_id()
        if not names or record is None:
            return values
        try:
            rows = rpc.call(model, "read", [[record]], {"fields": names})
        except Exception:
            return values
        if rows:
            values = {**values, **{n: rows[0].get(n) for n in names}}
        return values

    @property
    def pgadmin(self):
        if self._pg is None:
            from .pgadmin import PgAdminStep
            self._pg = PgAdminStep(self)
        return self._pg


__all__ = ["Odoo", "ToolError", "ExpectFailed", "Blocked", "meta"]
