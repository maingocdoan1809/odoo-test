"""Live Odoo UI checks for the hybrid executor."""
from urllib.parse import urlsplit
from uuid import uuid4

from .runner import Blocked, LocatorError
from ..ui.location import WHERE_JS


def save_response(response, model, record_id):
    request = response.request
    if request.method != "POST" or urlsplit(request.url).path not in {
        "/web/dataset/call_kw", f"/web/dataset/call_kw/{model}/web_save",
    }:
        return False
    try:
        params = request.post_data_json["params"]
        args = params["args"]
        return (params["model"] == model and params["method"] == "web_save"
                and args[0] == [record_id] and isinstance(args[1], dict) and bool(args[1]))
    except (KeyError, IndexError, TypeError, ValueError):
        return False


class BrowserUI:
    def __init__(self, live):
        self.live = live
        self.instance = live.instance
        self.o = live.o
        self.dispatcher = live.dispatcher

    def context(self, s):
        b = s["binding"]
        info = self.o.page.evaluate("""async () => {
            const r = await fetch('/web/session/get_session_info', {method:'POST',
                headers:{'Content-Type':'application/json'},
                body:JSON.stringify({jsonrpc:'2.0',method:'call',params:{},id:1})});
            const v = (await r.json()).result;
            const companies = document.cookie.split('; ').find(c=>c.startsWith('cids='));
            return [v.db,v.uid,companies ? Number(companies.slice(5).split(/[-,]/)[0])
              : v.user_companies?.current_company];
        }""")
        if (info != [b["db"], b["uid"], b["company"]] or self.live.profile != b["profile"]
                or self.live.ws != b["ws"] or self.live.env != b["env"]):
            raise Blocked("Wrong database, user, workspace or company")

    def location(self):
        loc = self.o.where()
        raw = self.o.page.evaluate(WHERE_JS)
        if raw.get("model") and raw["model"] != loc.get("model"):
            raise Blocked("Inconsistent UI model")
        return loc

    def verify(self, s, cmd):
        self.context(s)
        if s["instance"] != self.instance:
            raise Blocked("Browser changed")
        op, args, target = cmd["op"], cmd["args"], cmd["target"]
        loc = self.location()
        if loc.get("dialog"):
            raise Blocked("Unexpected modal")
        if op in {"open", "menu", "search", "new"}:
            if op in {"search", "new"} and loc.get("model") != target["model"]:
                raise Blocked("Wrong model before navigation")
            if self.o.page.locator(".o_form_button_save:visible, .o_selected_row .o_field_widget:visible").count():
                raise Blocked("Navigation could auto-save a draft")
            return None
        if loc.get("model") != target["model"] or (target.get("view") and loc.get("view") != target["view"]):
            raise Blocked("Wrong model or view")
        if target.get("id") is not None and loc.get("id") != target["id"]:
            raise Blocked("Wrong record")
        if op == "autosave":
            op = "save"
        if op in {"save", "set", "click", "read", "line.new", "line.input"}:
            if not target.get("view"):
                raise Blocked("Bind the approved view")
            if not target.get("id"):
                if (loc.get("id") or getattr(self.live, "draft", None) != (s["attempt"], target.get("draft"))
                        or not self.o.page.evaluate("""t => {
                            const root = document.querySelector('.o_form_view, .o_list_view .o_selected_row');
                            return root && root.dataset.oqaDraft === t;
                        }""", s["attempt"])):
                    raise Blocked("Missing draft identity")
        locator = cmd.get("locator")
        if op in ("line.new", "line.input"):
            from ..ui.controls import matches_label
            from ..ui import vocab
            if locator:
                raise Blocked("Cannot retarget an embedded line")
            table = self.o.form.lines._field(args["field"])
            row = table.locator(".o_selected_row:visible")
            if op == "line.new":
                links = [link for link in self.o.visible(vocab.selector("add_line"), table)
                         if matches_label(link, args["control"].strip().casefold())]
                if row.count() or len(links) != 1:
                    raise Blocked("Expected one approved add-line control and no edited row")
                return links[0].element_handle(), row
            if row.count() != 1 or row.get_attribute("data-oqa-line") != s["attempt"] + "." + args["line"]:
                raise Blocked("Wrong embedded row")
            return row.element_handle()
        if op == "click":
            if target.get("action") != args["name"]:
                raise Blocked("Wrong action")
            scope = self.o.page.locator(".o_form_view:visible")
            candidates = scope.get_by_role("button", name=locator, exact=True) if locator else scope.locator(
                'button[name="' + args["name"] + '"]:visible')
            if candidates.count() != 1:
                raise LocatorError("Select one visible button")
            button = candidates.element_handle()
            if not button or button.get_attribute("name") != target["action"] or button.get_attribute("type") != target.get("type"):
                raise Blocked("Wrong action or control type")
            return button
        if target.get("view") == "list" and op in {"save", "set"}:
            if len(self.o.list._inline_rows()) != 1 or locator:
                raise Blocked("Unverified inline target")
            if op == "save" and not target.get("marker", {}).get("value"):
                raise Blocked("Inline save requires a unique approved marker")
            return self.baseline(s, cmd) if op == "save" else None
        if op in {"read", "expect.field", "set"}:
            field = args.get("field") or args.get("name") or next(iter(args["values"]))
            if locator and locator.startswith("tab:"):
                tab_name = locator[4:].strip()
                if not tab_name:
                    raise LocatorError("Specify a visible notebook tab name")
                try:
                    self.o.notebook.open(label=tab_name)
                except Exception as exc:
                    raise LocatorError(f"Notebook tab unavailable: {tab_name}") from exc
                after = self.location()
                if (after.get("dialog") or after.get("model") != target["model"]
                        or (target.get("view") and after.get("view") != target["view"])
                        or (target.get("id") is not None and after.get("id") != target["id"])):
                    raise Blocked("Tab switch changed record or view")
                try:
                    return self.o.form.widget(field, for_read=op != "set")
                except Exception as exc:
                    raise LocatorError("Field unavailable") from exc
            if locator and locator != field:
                node = self.o.page.get_by_label(locator, exact=True)
                if node.count() != 1:
                    raise LocatorError("Select a unique field")
                if node.evaluate("e=>e.closest('.o_field_widget')?.getAttribute('name')") != field:
                    raise Blocked("Wrong field")
                resolved = node.locator('xpath=ancestor::*[contains(concat(" ", normalize-space(@class), " "), " o_field_widget ")][1]')
                if resolved.count() != 1 or not resolved.is_visible():
                    raise LocatorError("Field unavailable")
                if op == "set" and "o_readonly_modifier" in (resolved.get_attribute("class") or "").split():
                    raise LocatorError("Field is read-only")
                return resolved
            try:
                return self.o.form.widget(field, for_read=op != "set")
            except Exception as exc:
                raise LocatorError("Field unavailable") from exc
        if op == "save":
            controls = self.o.page.locator(".o_form_button_save:visible")
            if controls.count() != 1:
                raise LocatorError("Save unavailable")
            if locator and controls.get_attribute("title") != locator and controls.inner_text().strip() != locator:
                raise Blocked("Wrong Save control")
            if target.get("marker"):
                return self.baseline(s, cmd)
        elif locator:
            raise Blocked("No approved locator change")
        return None

    def observe(self):
        """Read-only snapshot for a paused command: location, proof screenshot, visible controls and notebook tabs."""
        data = {"location": self.location(), "image": self.proof()}
        try:
            from ..ui.elements import ELEMENTS_JS, element_line
            dom = self.o.page.evaluate(ELEMENTS_JS, 80)
            if isinstance(dom, dict) and isinstance(dom.get("elements"), list):
                data["elements"] = [element_line(e) for e in dom["elements"][:80]]
        except Exception:
            pass
        try:
            tabs = self.o.page.evaluate(
                "() => [...document.querySelectorAll('.o_notebook .nav-link')]"
                ".filter(e => e.offsetParent !== null).map(e => (e.innerText || '').trim()).filter(Boolean)"
            )
            if isinstance(tabs, list) and tabs:
                data["tabs"] = tabs[:20]
        except Exception:
            pass
        return data

    def proof(self):
        path = self.o.evidence_dir / ("hybrid-" + uuid4().hex + ".png")
        path.parent.mkdir(parents=True, exist_ok=True)
        self.o.page.screenshot(path=str(path))
        return str(path)

    def perform(self, s, cmd, control):
        op, args = cmd["op"], cmd["args"]
        if op == "read":
            return {"value": str(self.o.form.read(args["field"], control))}
        if op == "line.new":
            button, row = control
            button.click(timeout=3000)
            self.o.settle()
            if row.count() != 1 or self.location().get("dialog"):
                raise Blocked("An inline row was not opened")
            row.evaluate("(el,key) => el.dataset.oqaLine = key", s["attempt"] + "." + cmd["id"])
            return {"line": cmd["id"]}
        if op == "line.input":
            # Check the parent again after the journal flush. Never fill a newly selected row.
            current = self.verify(s, cmd)
            if not control.evaluate("(original, now) => original.isConnected && original === now", current):
                raise Blocked("Embedded editor changed before input")
            key = s["attempt"] + "." + args["line"]
            table = self.o.form.lines._field(args["field"])
            pinned = table.locator('.o_selected_row[data-oqa-line="' + key + '"]:visible')
            if pinned.count() != 1 or not control.evaluate("(el, row) => el === row", pinned.element_handle()):
                raise Blocked("Embedded editor was replaced")
            self.o.form.lines._fill(args["field"], pinned, args["values"], None)
            return {"line": args["line"]}
        if op == "click":
            control.click()
            self.o.settle()
            return {"location": self.location()}
        if op == "autosave":
            # Materialize the implicit save as an independently journaled effect before leaving.
            op = "save"
        target = cmd["target"]
        request = {"command": op, "args": args}
        acknowledged = False
        if op == "save" and not args.get("expect_error") and not target.get("marker"):
            with self.o.page.expect_response(
                lambda response: save_response(response, target["model"], target["id"]), timeout=10000
            ) as observed:
                reply = self.dispatcher.execute(request)
            response = observed.value
            payload = response.json()
            records = payload.get("result") if isinstance(payload, dict) and not payload.get("error") else None
            acknowledged = (response.ok and isinstance(records, list) and len(records) == 1
                            and isinstance(records[0], dict) and records[0].get("id") == target["id"])
        elif cmd.get("locator") and control is not None and op in {"set", "expect.field"}:
            reply = self.dispatcher.execute(request, field_control=control)
        else:
            reply = self.dispatcher.execute(request)
        if not reply["ok"] and reply.get("code") != "ASSERTION_FAILED":
            if op == "menu":
                return {"wrong_destination": True, "reason": reply.get("message") or "Menu unavailable", "effects": 0}
            return {"error": reply.get("code") or "TOOL"}
        loc = self.location()
        if op == "menu" and not loc.get("model"):
            from playwright.sync_api import TimeoutError as PlaywrightTimeout
            try:
                self.o.page.wait_for_function("() => !!(" + WHERE_JS + ")().model", timeout=4000)
            except PlaywrightTimeout:
                pass
            loc = self.location()
        if op == "save" and cmd["target"].get("view") == "list":
            marker = cmd["target"]["marker"]
            # Clicking an editable list row can start another draft instead of opening the form.
            rows = self.matches(cmd["target"])
            if len(rows) != 1 or self.o.list._inline_rows():
                raise Blocked("Saved inline record not uniquely committed")
            self.o.open(cmd["target"]["action_xmlid"], rows[0]["id"])
            loc = self.location()
            if loc.get("model") != cmd["target"]["model"] or self.o.form.read(marker["field"]) != marker["value"]:
                raise Blocked("Cannot verify saved inline record")
        if op in {"open", "menu", "new"} and loc.get("model") != cmd["target"]["model"]:
            if op == "menu":
                return {"wrong_destination": True, "location": loc, "proof": self.proof(), "effects": 0}
            raise Blocked("Wrong destination model")
        if op == "new":
            self.live.draft = (s["attempt"], cmd["id"])
            self.o.page.evaluate("""t => {
                const root = document.querySelector('.o_form_view, .o_list_view .o_selected_row');
                if (!root) throw Error('Missing editor');
                root.dataset.oqaDraft = t;
            }""", s["attempt"])
        if cmd.get("point"):
            proof = (reply.get("evidence") or [None])[-1] or self.proof()
            actual = reply.get("actual")
            reason = cmd["target"].get("refusal")
            mismatch = not reply["ok"] or bool(reason and reason not in str(actual))
            result = {"actual": actual, "mismatch": mismatch, "proof": proof, "location": loc}
            if op == "save":
                if reply["ok"]:
                    result["effects"] = 0
                elif s.get("baseline"):
                    confirmed = self.confirmed(s, cmd, loc)
                    result.update(confirmed, mismatch=True)
                else:
                    result["effects"] = "unknown"
            return result
        if op == "save":
            return self.confirmed(s, cmd, loc, acknowledged=acknowledged)
        return {"location": loc}

    def restore(self, s, cmd):
        self.context(s)
        if s["instance"] == self.instance:
            return not self.location().get("dialog")
        target = cmd["target"]
        if not target.get("id") or not target.get("action_xmlid"):
            return False
        self.o.open(target["action_xmlid"], target["id"])
        loc = self.location()
        return (not loc.get("dialog") and loc.get("model") == target["model"]
                and loc.get("id") == target["id"] and loc.get("view") == target["view"])

    def matches(self, target):
        marker = target["marker"]
        return self.o.rpc.search_read(target["model"], [[marker["field"], "=", marker["value"]]], ["id"], limit=2)

    def baseline(self, s, cmd):
        target = cmd["target"]
        marker = target["marker"]
        key = s["attempt"] + "." + cmd["id"]
        if marker["value"] != key or self.matches(target):
            raise Blocked("Save marker not fresh")
        read = self.o.list.inline_value if target["view"] == "list" else self.o.form.read
        if read(marker["field"]) != key:
            raise Blocked("Missing attempt marker on the edited record")
        return {"baseline": {"marker": key, "absent": True, "trial": s["trial"]}}

    def confirmed(self, s, cmd, loc, *, acknowledged=False):
        target = cmd["target"]
        marker = target.get("marker")
        if (not target.get("post") or loc.get("dialog") or loc.get("model") != target["model"]
                or loc.get("view") != "form" or not loc.get("id") or target.get("id", loc["id"]) != loc["id"]):
            raise Blocked("Save not attributable to this command")
        if marker:
            key = s["attempt"] + "." + cmd["id"]
            if s.get("baseline") != {"marker": key, "absent": True, "trial": s["trial"]} or marker["value"] != key:
                raise Blocked("Save not attributable to this command")
            rows = self.matches(target)
            if len(rows) != 1 or rows[0]["id"] != loc["id"]:
                raise Blocked("Save marker missing or ambiguous")
            fields = [*target["post"].items(), (marker["field"], key)]
        elif acknowledged:
            fields = list(target["post"].items())
        else:
            raise Blocked("Missing the browser's Save acknowledgement for this record")
        actual = {name: self.o.form.read(name) for name, _ in fields}
        if any(actual[name] != wanted for name, wanted in fields):
            raise Blocked("Save postcondition unconfirmed")
        return {"value": loc["id"], "actual": actual, "proof": self.proof(), "location": loc, "effects": 1}

    def reconcile(self, s, cmd):
        self.context(s)
        if cmd["op"] not in ("save", "autosave") or not s.get("baseline"):
            return None
        target = cmd["target"]
        if not target.get("marker"):
            return None
        if self.o.page.locator(".o_form_button_save:visible, .o_selected_row .o_field_widget:visible").count() or self.location().get("dialog"):
            return None
        rows = self.matches(target)
        if len(rows) != 1 or target.get("id", rows[0]["id"]) != rows[0]["id"]:
            return None
        self.o.open(target["action_xmlid"], rows[0]["id"])
        result = self.confirmed(s, cmd, self.location())
        if cmd.get("point"):
            result["mismatch"] = True
        return result
