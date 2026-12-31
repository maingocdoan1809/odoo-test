"""One signed-in Odoo browser page with step tracking, evidence and UI actions."""
import hashlib
import re
import time
from contextlib import contextmanager, suppress
from pathlib import Path

from .. import OqaError
from ..odoo import meta
from . import vocab
from . import js
from .diagnostics import expression_values, hidden_button_reason  # noqa: F401
from .controls import Controls, click_target, matching_buttons, matching_labels
from .dialog import Dialog
from .errors import ANSWER_S, NO_ANSWER, Blocked, ExpectFailed, SaveAccepted, ToolError, _num, norm  # noqa: F401 - re-exported
from .expect import Expects, FIND_S
from .form_memory import FormMemory
from .free import Free
from .identity import Identity
from .list_checks import ListChecks
from .intent import Intent
from . import legend
from .proof import Proof, forms
from .shadow import Shadow
from .location import describe, where as locate
from .notebook import Notebook
from .pointer import Pointer
from .navigation import open_window_action

VIEWPORT = {"width": 1920, "height": 1080}
SETTLE_S = 8.0          # max wait for Odoo to go quiet; then we act anyway and the next check decides
STANDARD_VIEWS = ("form", "kanban", "list", "hierarchy", "calendar", "pivot", "graph", "activity")


def last_numbers(folder):
    """(step, picture) numbers already used there. A browser that is opened again goes on after them: the pictures of finished cases stay."""
    found = [(int(m[1]), int(m[2] or 0)) for p in folder.glob("s*.png") if (m := re.match(r"s(\d+)_(\d+)?", p.name))]
    return max((step for step, _ in found), default=0), max((shot for _, shot in found), default=0)


# Outline colours of a picture: a check that saw what it expected, one that did not, a control an action used
PASSED, WRONG, USED = "#1a7f37", "#e5383b", "#1971c2"


class Odoo(ListChecks, Identity, Pointer, FormMemory, Expects, Proof):
    intent = Intent()                                   # nothing required until a plan says so
    shadow = None                                       # the form simulation, set by __init__
    compact_evidence = False
    picture = None                                      # the last picture of the running operation that outlines what it clicked or compared
    sent = False                                        # the running operation did its decisive click: an error after it says nothing about the effect

    def __init__(self, page, rpc, *, evidence_dir, case="", under_test=(), setup_allowed=None, sitemap_screens=None,
                 plan=None, compact_evidence=False, step_progress=None):
        self.page, self.rpc = page, rpc
        self.intent = Intent(plan)                      # what the approved testcase requires on screen, per step
        self.shadow = Shadow(self)                      # Odoo's Form replayed beside the run: warnings only
        self.evidence_dir = Path(evidence_dir)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.steps_before, self.shots_before = last_numbers(self.evidence_dir)
        self.case = case
        self.under_test = {(m, op) for m, op in under_test}
        self.setup_allowed = None if setup_allowed is None else {tuple(entry) for entry in setup_allowed}
        self.screens = sitemap_screens or {}           # xmlid -> parsed screen (meta.screen)
        self.log = {"steps": [], "rpc_writes": [], "observed": []}
        self.current = None
        self.compact_evidence = compact_evidence
        self.in_setup = False
        self.model = None                              # model of the screen on display
        self.action_xmlid = None
        self.action_view_modes = []                    # ordered view modes of the opened window action
        self.default_view = None                       # initial view type the opened action displays first
        self._action_models = {}
        self._shot_hashes = {}                                # digest of a picture -> its evidence item
        from .listview import ListView
        from .script import Script
        from .rpc_checks import RpcChecks
        from .widgets import Form
        self.form, self.list = Form(self), ListView(self)
        self.notebook = Notebook(self)
        self.step_progress = step_progress
        self.dialog, self.control = Dialog(self), Controls(self)
        self.free = Free(self)
        self.script = Script(self)
        self.rpc_checks = RpcChecks(self)
        from .inspect import Inspect
        self.inspect = Inspect(self)
        self._pg = None
        page.add_init_script(js.PENDING_HOOK)
        try:
            page.evaluate(js.PENDING_HOOK)
        except Exception:
            pass

    @contextmanager
    def setup(self, *, strict=False):
        """Preparation the testcase does not check: RPC writes are allowed here only, and never on what the case tests."""
        if self.log["steps"]:
            raise ToolError("o.setup() must come before step 1.")
        if strict:
            self._strict_setup = True
        was_in_setup = self.in_setup
        self.in_setup = True
        try:
            yield
        finally:
            self.in_setup = was_in_setup

    @contextmanager
    def point(self, k, text=""):
        """Mark which expected point of the step the checks inside prove: `with o.point(2, "Số màu đỏ"): o.expect_...`.
        The result lists every point with the checks that cover it; a point nothing proves is shown as not checked."""
        if self.current is None:
            raise ToolError("o.point belongs inside a step: with o.step(n, title): with o.point(k, text): ...")
        rec = {"k": k, "text": text, "checks": []}
        self.current.setdefault("points", []).append(rec)
        before = len(self.current["checks"])
        try:
            yield rec
        finally:
            rec["checks"] = [c["detail"] for c in self.current["checks"][before:]]

    def _publish_step(self, record):
        if self.step_progress is not None:
            with suppress(OSError):
                self.step_progress({k: v for k, v in record.items() if k not in {"started", "diagnosis"}})

    def missing_steps(self, approved):
        recorded = {step["n"] for step in self.log["steps"]}
        return [number for number in approved if number not in recorded]

    def blocked_step(self, default=None):
        return next((step["n"] for step in reversed(self.log["steps"]) if step["status"] == "BLOCKED"), default)

    def run_evidence(self):
        evidence = {key: self.log.get(key, []) for key in
                    ("rpc_writes", "write_notes", "free", "findings", "oracle", "shared", "exclusive")}
        evidence["steps"] = [{key: value for key, value in step.items() if key != "started"}
                             for step in self.log["steps"]]
        evidence["observed"] = sorted(set(self.log["observed"]))[:200]
        return evidence

    def reach_for_inspection(self, actions):
        for action in actions:
            op, _, name = action.partition("=")
            self.free("ui", why="inspect: reach the part of the screen to read", op=op, name=name)

    @contextmanager
    def step(self, n, title=""):
        unsaved = bool(self.visible(".o_form_dirty", self.page, timeout=0))
        rec = {"n": n, "title": title, "status": "RUNNING", "evidence": [], "checks": [], "started": time.time(),
               "start_url": self.page.url, "start_unsaved": unsaved}
        self.log["steps"].append(rec)
        self.current = rec
        self._phase_shot(rec, "before")
        self._publish_step(rec)
        try:
            yield rec
        except ExpectFailed as e:
            rec.update(status="FAIL", error=str(e), at=describe(self.where()))
            if self.picture and self.picture["ok"]:             # it outlines something that was right, or what the check clicked on its way
                self.picture = None
            outlined = self.picture
            self.shot("FAIL: " + str(e), ok=False)
            self.picture = outlined or self.picture             # the picture that outlines what was wrong says more than this one
            raise
        except Blocked as e:
            rec.update(status="BLOCKED", error=str(e))
            raise
        except Exception as e:
            rec.update(status="ERROR", error=str(e), diagnosis=getattr(e, "diagnosis", None) or self.diagnose(),
                       at=describe(self.where()))
            before = self.picture
            self.shot("ERROR: " + str(e), ok=False)
            self.picture = before                               # a tool error is no picture of a check
            raise
        else:
            if not rec["checks"]:
                rec.update(status="ERROR", error=f"Step {n} has no check: add an o.expect_* call that proves its expected result.")
                raise ToolError(rec["error"])
            rec["status"] = "PASS"
        finally:
            rec["seconds"] = round(time.time() - rec["started"], 2)
            if rec["status"] != "BLOCKED":
                self._phase_shot(rec, "after")
            self.current = None
            self._publish_step(rec)

    def settle(self, timeout=SETTLE_S):
        if self.script.holding:
            return
        try:
            self.page.wait_for_function(js.QUIET, timeout=timeout * 1000, polling=100)
        except Exception:
            pass

    def quiet(self):
        """Odoo is not loading anything now."""
        try:
            return bool(self.page.evaluate(js.QUIET))
        except Exception:
            return True

    def diagnose(self):
        try:
            snapshot = self.page.evaluate(js.SNAPSHOT)
        except Exception as e:
            return {"error": str(e)}
        return {**snapshot, "location": describe(self.where())} if isinstance(snapshot, dict) else snapshot

    def where(self):
        """Model, record id, view, title and open dialog on screen: which record the next check reads."""
        return locate(self)

    def current_view(self):
        """Active top-level Odoo view type on screen, checking the opened action's initial view first."""
        root = self.scope()
        ordered = []
        if isinstance(self.default_view, str) and self.default_view in STANDARD_VIEWS:
            ordered.append(self.default_view)
        for mode in STANDARD_VIEWS:
            if mode not in ordered:
                ordered.append(mode)
        for mode in ordered:
            if self.visible(f".o_{mode}_view{js.TOP_LEVEL}", root, timeout=0):
                return mode
        view = (self.where() or {}).get("view")
        if isinstance(view, str) and view:
            return "list" if view == "tree" else view
        return self.default_view if isinstance(self.default_view, str) else None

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
        modal = self.page.locator(".modal:visible:not(.o_inactive_modal) .modal-content")
        return modal.last if modal.count() else self.page

    def visible(self, selector, root=None, timeout=FIND_S, *, matching_label=None):
        from playwright.sync_api import TimeoutError as BrowserTimeout

        root = root or self.scope()
        loc = root.locator(f":is({selector}):visible")
        if timeout > 0:
            try:
                loc.first.wait_for(state="visible", timeout=timeout * 1000)
            except BrowserTimeout:
                return []
        return loc.all() if matching_label is None else matching_labels(loc, matching_label)

    def _phase_shot(self, rec, phase):
        """The picture before a step starts, and the one after it ends (the last outlined check picture, else a plain one).
        The dashboard shows them side by side for every step."""
        if self.compact_evidence:
            return
        if phase == "after":
            framed = [e for e in rec["evidence"] if e.get("framed") and e.get("phase") != "before"]
            if framed:
                framed[-1]["phase"] = "after"
                return
        try:
            data = self.page.screenshot(type="png")
        except Exception:
            return
        path = self.evidence_dir / f"s{rec['n']:02d}_{phase}.png"
        path.write_bytes(data)
        rec["evidence"].append({"path": str(path), "caption": "Trước bước" if phase == "before" else "Sau bước", "ok": True,
                                "framed": False, "phase": phase, "at": describe(self.where())})

    def shot(self, caption, targets=(), ok=True, *, checked=False):
        """Screenshot with the targets outlined: red when `ok` is False, green when a check proves it (`checked`), else blue.
        The picture of a check, right or wrong, numbers its outlines and explains them in a strip under the screen.
        Identical pictures are kept once."""
        if self.compact_evidence and ok:
            return None
        explained = checked or not ok
        colour = WRONG if not ok else PASSED if checked else USED
        handles = []
        for t in targets:
            try:
                handles.append(t.element_handle(timeout=1000))
            except Exception:
                pass
        handles = [h for h in handles if h]
        if handles:
            try:
                scrolled = handles[0].evaluate(
                    "e => { const r = e.getBoundingClientRect();"
                    " if (r.top < 0 || r.bottom > window.innerHeight || r.left < 0 || r.right > window.innerWidth) {"
                    " e.scrollIntoView({block: 'center', inline: 'nearest'}); return true; } return false; }"
                )
                if scrolled:
                    self.page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
            except Exception:
                pass
            self.page.evaluate(js.HIGHLIGHT, [handles, colour, explained])
        regions = []
        for h in handles:
            try:
                box = h.bounding_box()
            except Exception:
                box = None
            if box:
                regions.append({"x": round(box["x"]), "y": round(box["y"]), "w": round(box["width"]), "h": round(box["height"])})
        try:
            data = self.page.screenshot(type="png")
        finally:
            if handles:
                try:
                    self.page.evaluate(js.UNHIGHLIGHT, handles)
                except Exception:
                    pass
        if explained:
            data = legend.below(self.page, data, legend.words(caption, ok, len(regions)), colour)
        digest = hashlib.sha1(data).hexdigest()
        if digest in self._shot_hashes:
            self.picture = self._shot_hashes[digest] if handles or explained else self.picture
            return self._shot_hashes[digest]
        n = self.current["n"] if self.current else 0
        path = self.evidence_dir / f"s{n:02d}_{self.shots_before + len(self._shot_hashes) + 1:03d}.png"
        path.write_bytes(data)
        item = {"path": str(path), "caption": caption, "ok": ok, "framed": bool(handles), "at": describe(self.where())}
        self._shot_hashes[digest] = item
        self.picture = item if handles or explained else self.picture
        if regions:
            item["regions"], item["viewport"] = regions, self.page.viewport_size and [self.page.viewport_size["width"], self.page.viewport_size["height"]]
        if self.current is not None:
            self.current["evidence"].append(item)
        return item

    def _check(self, kind, detail, targets=(), *, screenshot=True, expected=None):
        if self.current is None:
            raise ToolError("Checks belong inside a step: with o.step(n, title): ...")
        record = {"kind": kind, "detail": detail, "at": describe(self.where())}
        if expected is not None:
            record.update(expected=str(expected)[:200], items=forms(expected)[:30], source=self.source_of(expected))
        self.current["checks"].append(record)
        if screenshot and not self.compact_evidence:
            self.picture = None                                 # not a control the check used on its way
            self.shot(detail, targets, checked=True)
            if targets:
                from .evidence_context import capture_form_header
                capture_form_header(self)

    def expect_save_refused(self):
        """Assert a visible refusal after actually submitting the form."""
        try:
            message = self.form.save(expect_error=True, retry_obscured=False)
        except SaveAccepted as exc:
            raise ExpectFailed(str(exc), "save refused", "save succeeded") from exc
        self._check("save_refused", str(message), expected="save refused")
        return message

    def _action_url(self, action_id, res_id=None):
        if self.rpc.major >= 18 or (self.rpc.major == 17 and str(self.rpc.version[1]) >= "2"):
            return f"/odoo/action-{action_id}" + (f"/{res_id}" if res_id else "")
        return f"/web#action={action_id}" + (f"&id={res_id}&view_type=form" if res_id else "")

    def open(self, xmlid, record=None, *, public=False):
        """Open a window action by XML ID (action numbers differ between databases). record: id to open in form.
        A path or URL (`/inquiry`, `https://...`) opens that page instead; public=True visits it with no login, as a visitor."""
        if str(xmlid).startswith(("/", "http://", "https://")):
            if record is not None:
                raise ToolError("o.open(url) takes no record: put it in the URL.")
            self.action_xmlid, self.action_view_modes, self.default_view = None, [], None
            self.free.do_goto(xmlid, public=public)
            return self
        if public:
            raise ToolError("o.open(public=True) needs a path or URL, not an XML ID: a visitor has no backend action.")
        try:
            action = self.rpc.action(xmlid)
        except OqaError as e:
            raise ToolError(str(e))
        open_window_action(self, xmlid, action, record)
        return self

    def close_public(self):
        """Leave a public visit (o.open(url, public=True)) and return to the signed-in page."""
        self.free.do_close_public()
        return self

    def as_profile(self, profile):
        """Context manager: run checks as another workspace profile (e.g. a Japanese user) in an isolated browser context."""
        from .locale import as_profile
        return as_profile(self, profile)

    def _wait_view(self, selector=".o_view_controller, .o_form_view, .o_list_view, .o_kanban_view, .o_calendar_view, .o_pivot_view, .o_graph_view, .o_activity_view, .o_hierarchy_view, .o_action"):
        try:
            self.page.wait_for_selector(selector, state="visible", timeout=20000)
        except Exception as e:
            hint = self.diagnose()
            shown = (hint.get("dialogs") or [""])[0][:300]
            raise ToolError(f"The screen did not open ({selector}).{' Odoo shows: ' + shown if shown else ''}", hint) from e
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
            if action_id in self._action_models:
                self.model = self._action_models[action_id]
                return
            try:
                rows = self.rpc.call("ir.actions.act_window", "read", [[action_id]], {"fields": ["res_model"]})
                if rows and rows[0].get("res_model"):
                    self.model = self._action_models[action_id] = rows[0]["res_model"]
                    return
            except Exception:
                pass
        m = re.search(r"/odoo/(?:[\w-]+/)*([a-z_]+\.[\w.]+)(?:/|$)", url)
        if m:
            self.model = m.group(1)

    def menu(self, path, ready=None):
        """Click through menus by visible labels: 'Sales / Orders / Quotations'. Use when the testcase checks the menu path itself.
        ready: a selector that proves the screen is open, for a custom OWL screen that has no standard Odoo view (a dashboard, a heatmap)."""
        self.action_xmlid = None
        self.action_view_modes = []
        self.default_view = None
        parts = [p.strip() for p in path.split("/") if p.strip()]
        self.page.locator(".o_navbar_apps_menu button, .o_menu_toggle").first.click()
        self.page.locator(".o_app, .dropdown-item.o_app").filter(has_text=re.compile(r"^\s*" + re.escape(parts[0]) + r"\s*$")).first.click()
        self.settle()
        from playwright.sync_api import TimeoutError as BrowserTimeout
        # Another app can still own the navbar and have identically named sections.
        brand = self.page.locator(".o_menu_brand")
        if brand.count():
            try:
                brand.filter(has_text=re.compile(r"^\s*" + re.escape(parts[0]) + r"\s*$")).first.wait_for(
                    state="visible", timeout=10000)
            except BrowserTimeout as exc:
                raise ToolError(f"Application {parts[0]!r} did not become active.", self.diagnose()) from exc
        for label in parts[1:]:
            item = self.page.locator(".o_menu_sections .dropdown-toggle, .o_menu_sections a, .o_menu_sections .dropdown-item, .o_menu_sections button").filter(
                has_text=re.compile(r"^\s*" + re.escape(label) + r"\s*$"))
            # A visible child can have the exact label of its parent (Sales / Products / Products).
            child = self.page.locator(".o_menu_sections .dropdown-menu .dropdown-item:visible, "
                                      ".o-dropdown--menu .dropdown-item[data-menu-xmlid]:visible").filter(
                has_text=re.compile(r"^\s*" + re.escape(label) + r"\s*$"))
            if child.count() > 1:
                raise ToolError(f"Ambiguous menu item {label!r} under {path!r}.", self.diagnose())
            if child.count() == 1:
                item = child
            try:
                item.first.wait_for(state="visible", timeout=2000)
            except BrowserTimeout:
                raise ToolError(f"Menu {label!r} not found under {path!r}.", self.diagnose())
            # A floating dropdown is mounted asynchronously. Do not resolve a child
            # against the navbar until the current parent has opened its menu.
            dropdown = item.first.evaluate("el => el.classList.contains('dropdown-toggle')")
            if label == parts[-1]:
                self.shot(f"Menu {path}", [item.first])
            self._click_target(item.first)
            if dropdown is True:
                self.page.locator(".o-dropdown--menu:visible, .o_menu_sections .dropdown-menu:visible").first.wait_for(
                    state="visible", timeout=4000)
            self.settle()
        self._wait_view(ready) if ready else self._wait_view()

    def back(self, label=None):
        self.control.back(label)

    def reload(self):
        """Load the page again, as F5: Odoo keeps menus such as Print from the first time it opened a screen."""
        self.page.reload(wait_until="domcontentloaded", timeout=30000)
        self._wait_view()
        self.settle()

    def _click_target(self, target):
        click_target(self.page, target)

    def new(self):
        btn = self.visible(".o_list_button_add, .o-kanban-button-new, .o_form_button_create, .o_hierarchy_button_add", self.page)
        if not btn:
            raise ToolError("No New button on this screen.", self.diagnose())
        self.shot("New", btn[:1])
        btn[0].click()
        self._wait_view(".o_form_view, .o_list_view .o_data_row.o_selected_row .o_field_widget")
        self.shadow and self.shadow.reset()

    def click(self, name=None, label=None, confirm=None):
        """A button or tab by its technical name (preferred) or its exact label. Exactly one visible match is required.
        `name` also accepts the action XML ID shown by the sitemap for an `type="action"` button.
        confirm=True accepts the confirmation dialog that follows, False cancels it."""
        root = self.scope()
        found = matching_buttons(self, root, name=name, label=label)
        if not found:
            if label and norm(label).casefold() in {"import", "import records", "nhập", "nhập bản ghi", "インポート"}:
                self.list.open_import()
                return
            if self.visible(".o_notebook", root, timeout=0):
                self.notebook._explain_missing(name, label)
            hint = self.diagnose()
            raise ToolError(f"Button {name or label!r} is not visible here.{hidden_button_reason(self, name, label, hint)}", hint)
        if len(found) > 1:
            raise ToolError(f"{len(found)} visible buttons match {name or label!r}: scope the step (dialog, record) first.", self.diagnose())
        self.shot(f"Click {label or name}", found)
        self.sent = True
        self._click_target(found[0])
        self.page.wait_for_timeout(150)
        self.settle(ANSWER_S)
        if confirm is not None:
            self._answer_dialog(confirm)
        try:
            if getattr(self, "page", None) and self.page.locator(".o_notification:visible, .modal:visible:not(.o_inactive_modal) .modal-content").count():
                self.shot(f"After click {label or name}")
        except Exception:
            pass

    def _button_selector(self, name, tabs=False):
        if "." in name:
            try:
                model, action_id = self.rpc.xmlid(name)
                if model.startswith("ir.actions."):
                    name = str(action_id)
            except OqaError:
                pass
        selector = f"button[name='{name}']"
        return f"{selector}, [role=tab][name='{name}']" if tabs else selector

    def _answer_dialog(self, confirm, *, required=True):
        dialogs = self.visible(js.MODAL, self.page, timeout=2)
        if not dialogs:
            if required:
                raise ToolError("No confirmation dialog appeared.", self.diagnose())
            return
        selector = ".modal-footer button" + (".btn-primary" if confirm else ":not(.btn-primary)")
        buttons = self.visible(selector, dialogs[-1], timeout=0)
        if len(buttons) != 1:
            raise ToolError("The dialog has no unique confirmation button. Choose the intended button by name or label.", self.diagnose())
        self.shot("Confirm dialog" if confirm else "Dismiss dialog", buttons)
        self._click_target(buttons[0])
        with suppress(Exception):
            dialogs[-1].wait_for(state="hidden", timeout=3000)
        self.settle()

    def _select_open_record_in_list(self):
        """A form that has no Actions menu (Odoo hides it when the view offers no action): do what a person does, go back to the
        list the record came from, tick the record and use the list's Actions menu. False when there is no such list."""
        if not self.visible(".o_form_view", self.page, timeout=0):
            return False
        crumbs = self.visible(".o_breadcrumb a", self.page, timeout=0)
        current = self.visible(".o_breadcrumb .active", self.page, timeout=0)
        name = norm(current[-1].inner_text()) if current else ""
        if not crumbs or not name:
            return False
        self.shot(f"No Actions menu on the form: back to {norm(crumbs[-1].inner_text())} to select {name}", [crumbs[-1]])
        self._click_target(crumbs[-1])
        self._wait_view()
        try:
            self.list.select_row(name)
        except ToolError:
            self.list._search(self.page, "", name, by_default=True)
            self.list.select_row(name)
        return True

    def _actions_toggle(self):
        """The Actions (gear) button of the screen's own control panel. A form can embed other views (the chatter's activity list)
        that carry a gear of their own; those sit inside the content area, the screen's own sits above it."""
        toggler = self.visible(js.ACTIONS_TOGGLE, self.scope())
        if len(toggler) > 1:
            own = [t for t in toggler if t.evaluate("e => { const cp = e.closest('.o_control_panel'); return !!cp && !cp.closest('.o_content'); }")]
            toggler = own or toggler
        return toggler

    def _open_actions(self):
        toggler = self._actions_toggle()
        if len(toggler) != 1 and self._select_open_record_in_list():
            toggler = self._actions_toggle()
        if len(toggler) != 1:
            raise ToolError("No unique Actions menu on this screen. Select rows first for batch actions.", self.diagnose())
        if toggler[0].get_attribute("aria-expanded") != "true":
            toggler[0].click()

    def action_menu(self, label, *, confirm=None):
        """Choose an Actions item. With confirm=True or False, answer a confirmation dialog if one appears."""
        self._open_actions()
        item = [i for i in self.visible(".o-dropdown--menu .dropdown-item, .dropdown-menu .dropdown-item", self.page) if norm(i.inner_text()) == norm(label)]
        if len(item) != 1:
            offered = [norm(i.inner_text()) for i in self.visible(".o-dropdown--menu .dropdown-item, .dropdown-menu .dropdown-item", self.page, timeout=0)]
            why = ""
            if not item and re.search(vocab.get("archive_words"), label, re.I):
                try:
                    if self.model and "active" not in (self.rpc.fields(self.model) or {}):
                        why = f" Model {self.model} has no `active` field in this database, so Odoo offers no archive here (environment, not the script)."
                except Exception:
                    pass
            raise ToolError(f"Actions menu has {len(item)} items matching {label!r}; need exactly one. Offered: {offered}.{why}", self.diagnose())
        original = self.form_fixture() if item[0].locator(".fa-clone").count() == 1 else None
        self.shot(f"Actions > {label}", item)
        copied_since = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()) if original else None
        self.sent = True
        item[0].click()
        self.settle(ANSWER_S)
        if original and original[1] is not None:
            self.remember_saved_fixture(original, copied_since=copied_since)
        if confirm is not None:
            self._answer_dialog(confirm, required=False)
        self._refuse_if_error_dialog(f"Actions > {label}")

    def _refuse_if_error_dialog(self, action):
        """Odoo answered the action with an error dialog (validation error, access error, server error): the action did not take effect.
        Take the picture of it and say what it says, instead of letting the script go on as if the action had worked."""
        dialogs = self.visible(js.MODAL, self.page, timeout=1)
        for dialog in dialogs[-1:]:
            title = norm((dialog.locator(".modal-title").first.inner_text() if dialog.locator(".modal-title").count() else ""))
            if re.search(NO_ANSWER, title, re.I):
                raise ToolError(f"{action} got no answer from Odoo, which shows {title!r}.", self.diagnose())
            if "o_error_dialog" in (dialog.get_attribute("class") or "") or re.search(r"error|エラー|lỗi|invalid|warning|警告|cảnh báo", title, re.I):
                body = norm(dialog.locator(".modal-body").first.inner_text()) if dialog.locator(".modal-body").count() else ""
                self.shot(f"{action} was refused: {title}", [dialog], ok=False)
                raise ToolError(f"{action} was refused by Odoo with the dialog {title!r}: {body[:600]}", self.diagnose())


__all__ = ["Odoo", "ToolError", "ExpectFailed", "Blocked", "meta"]
