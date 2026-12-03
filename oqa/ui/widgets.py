"""Form and list of the Odoo web client, by technical names. Every Odoo-base lesson of v1 lives here once (LESSONS.md §4)."""
import datetime as dt
import re
import time

from ..odoo import meta
from . import js
from .session import FIND_S, ToolError, norm

TEXT_TYPES = {"char", "text", "integer", "float", "monetary", ""}
# suggestion lists of many2one (17+: o-autocomplete; 16: ui-autocomplete) and of the select menus Odoo 18-19 draws for selections
OPTIONS = (".o-autocomplete--dropdown-menu .o-autocomplete--dropdown-item, .ui-autocomplete li, .o-autocomplete .dropdown-menu li, "
           ".o-overlay-container .o_popover [role=menuitem], .o-overlay-container [role=option], .o_select_menu_menu .o_select_menu_item, "
           ".o-dropdown--menu .o_select_menu_item")


class Form:
    def __init__(self, o):
        self.o = o

    # ------------------------------------------------------------------ locating
    def values(self):
        try:
            raw = self.o.page.evaluate(js.FORM_VALUES)
        except Exception:
            return {}
        return {k: (False if v in ("", None) else v) for k, v in raw.items()}

    def _why(self, name, mod=None):
        form = self.o._form_meta()
        if not form:
            return ""
        f = next((f for f in form["fields"] if f["name"] == name), None)
        if not f:
            return f" The form view of {self.o.model} has no field {name!r}."
        if mod == "readonly" and f.get("readonly") in (True, "1", "True"):
            return " It is always read-only on this form (computed or locked): do not set it, only check it."
        only = {k: (f.get(k) if k == mod or mod is None else False) for k in ("invisible", "readonly")}
        reason = meta.why({**f, **only}, self.values())
        return f" {reason}." if reason else ""

    def widget(self, name, for_read=False):
        """The one visible widget of field `name` (in the top dialog if any). A field rendered twice: the visible, editable one."""
        root = self.o.scope()
        found = self.o.visible(f".o_field_widget[name='{name}']", root)
        if not found and root is not self.o.page:
            found = self.o.visible(f".o_field_widget[name='{name}']", self.o.page, timeout=0.5)
        if not found:
            raise ToolError(f"Field {name!r} is not visible on this screen.{self._why(name, 'invisible')}", self.o.diagnose())
        if not for_read:
            editable = [w for w in found if "o_readonly_modifier" not in (w.get_attribute("class") or "")]
            if not editable:
                raise ToolError(f"Field {name!r} is read-only now.{self._why(name, 'readonly')}", self.o.diagnose())
            found = editable
        return found[0]

    def _type(self, name):
        if not self.o.model:
            return ""
        try:
            return self.o.rpc.fields(self.o.model).get(name, {}).get("type", "")
        except Exception:
            return ""

    # ------------------------------------------------------------------ reading
    def read(self, name, w=None):
        w = w or self.widget(name, for_read=True)
        cb = w.locator("input[type=checkbox]")
        if cb.count():
            return "True" if cb.first.is_checked() else "False"
        sel = w.locator("select")
        if sel.count():
            return sel.first.evaluate("s => s.options[s.selectedIndex] && s.value !== '__None__' && s.value !== 'false' ? s.options[s.selectedIndex].text : ''")
        inp = w.locator("input:not([type=hidden]), textarea")
        if inp.count() and inp.first.is_visible():
            v = inp.first.input_value()
            return "" if v in ("__None__", "false") else v
        radio = w.locator("input[type=radio]:checked")
        if radio.count():
            return norm(radio.first.locator("xpath=..").inner_text())
        badge = w.locator(".o_tag, .badge")
        if badge.count():
            return ", ".join(norm(badge.nth(i).inner_text()) for i in range(badge.count()))
        return w.inner_text()

    def value(self, name):
        v = norm(self.read(name))
        self.o.log["observed"].append(v)
        return v

    # ------------------------------------------------------------------ writing
    def set(self, **values):
        """Fill fields in the order given (put a field before the ones it controls: record type before category)."""
        for name, value in values.items():
            self._set_one(name, value)
            self.o.settle()

    def _set_one(self, name, value):
        o = self.o
        if not isinstance(value, (list, tuple)):
            try:
                current = norm(self.read(name, self.widget(name, for_read=True)))
                wanted = norm(value if not hasattr(value, "strftime") else "")
                if wanted and current == wanted:
                    return
            except ToolError:
                pass
        w = self.widget(name)
        ftype = self._type(name)
        cls = w.get_attribute("class") or ""
        if w.locator("select").count():                    # many2one/selection drawn as a <select> (e.g. widget="selection")
            return self._select(w, name, value)
        if ftype in ("many2one",) or "o_field_many2one" in cls:
            return self._pick(w, name, value)
        if ftype in ("many2many",) or "o_field_many2many_tags" in cls:
            for v in (value if isinstance(value, (list, tuple)) else [value]):
                self._pick(w, name, v)
            return
        if ftype == "boolean" or w.locator("input[type=checkbox]").count():
            cb = w.locator("input[type=checkbox]").first
            if cb.is_checked() != bool(value):
                cb.click(force=True)
            return
        if ftype == "selection" or w.locator("select").count() or w.locator("input[type=radio]").count():
            return self._select(w, name, value)
        if ftype in ("date", "datetime"):
            return self._date(w, value, ftype)
        if ftype == "html" or w.locator(".odoo-editor-editable, .note-editable, [contenteditable=true]").count():
            ed = w.locator(".odoo-editor-editable, .note-editable, [contenteditable=true]").first
            ed.click()
            o.page.keyboard.press("Control+A")
            o.page.keyboard.insert_text(str(value))
            return
        if "o_priority" in cls:
            stars = w.locator(".o_priority_star")
            stars.nth(int(value) - 1).click()
            return
        inp = w.locator("input:not([type=hidden]), textarea").first
        if not inp.count():
            raise ToolError(f"Field {name!r} ({ftype or 'unknown type'}) has no input to type in.", o.diagnose())
        inp.fill(str(value))
        inp.press("Tab")

    def _pick(self, w, name, value):
        """Type, then choose Odoo's own suggestion: the exact text, or the only one that contains it. The list re-renders while
        Odoo searches, so it is read in one go and clicked by text."""
        o = self.o
        inp = w.locator("input").first
        inp.click()
        inp.fill(str(value))
        want = norm(value)
        end = time.time() + FIND_S
        texts = []
        while time.time() < end:
            o.settle(1)
            texts = o.page.locator(OPTIONS).evaluate_all(
                "els => els.filter(e => e.offsetWidth || e.offsetHeight).map(e => [(e.innerText || '').trim().replace(/\\s+/g, ' '), e.className])")
            real = [t for t, cls in texts if t and "o_m2o_dropdown_option" not in cls
                    and not re.match(r"^(Search More|Create|Start typing|Tìm thêm|Tạo|もっと検索|作成)", t, re.I)]
            choice = next((t for t in real if t == want), None)
            if choice is None and len(real) == 1 and want.lower() in real[0].lower():
                choice = real[0]
            if choice is not None:
                o.page.locator(OPTIONS).filter(has_text=re.compile(r"^\s*" + re.escape(choice) + r"\s*$")).first.click(timeout=3000)
                self._confirm_choice(name, choice)
                return
            if len(real) > 1 and time.time() > end - 1:
                inp.press("Escape")
                raise ToolError(f"{name}: {len(real)} choices match {value!r}: {real[:8]}. Give the exact text.", o.diagnose())
            o.page.wait_for_timeout(150)
        inp.press("Escape")
        raise ToolError(f"{name}: no choice matches {value!r} (offered: {[t for t, _ in texts][:8]}).", o.diagnose())

    def _confirm_choice(self, name, choice):
        """Read the field back after choosing (onchanges may re-render it). A choice that did not take is reported now."""
        end = time.time() + FIND_S
        got = ""
        while time.time() < end:
            self.o.settle(1)
            try:
                got = norm(self.read(name, self.widget(name, for_read=True)))
            except ToolError:
                return                                       # the field disappeared after the onchange: nothing to compare
            if got and (got == norm(choice) or norm(choice) in got or got in norm(choice)):
                return
            self.o.page.wait_for_timeout(150)
        raise ToolError(f"{name}: chose {choice!r} but the field shows {got!r} afterwards.", self.o.diagnose())

    def first_choice(self, name, w=None):
        """Choose the first real option the form offers for a many2one / selection (Odoo 16-19 widgets). Returns its text."""
        o = self.o
        w = w or self.widget(name)
        sel = w.locator("select")
        if sel.count():
            opts = sel.first.evaluate("s => [...s.options].map(o => [o.value, o.text.trim()])")
            opts = [(v, t) for v, t in opts if v not in ("__None__", "false", "") and t]
            if not opts:
                raise ToolError(f"{name}: the form offers no option.", o.diagnose())
            sel.first.select_option(value=opts[0][0])
            self._confirm_choice(name, opts[0][1])
            return opts[0][1]
        radio = w.locator("input[type=radio]")
        if radio.count():
            radio.first.check(force=True)
            return norm(radio.first.locator("xpath=..").inner_text())
        inp = w.locator("input").first
        inp.click()
        inp.fill("")
        end = time.time() + FIND_S
        while time.time() < end:
            o.settle(1)
            texts = o.page.locator(OPTIONS).evaluate_all(
                "els => els.filter(e => e.offsetWidth || e.offsetHeight).map(e => [(e.innerText || '').trim().replace(/\\s+/g, ' '), e.className])")
            real = [t for t, cls in texts if t and t != "__None__" and "o_m2o_dropdown_option" not in cls
                    and not re.match(r"^(Search More|Create|Start typing|Tìm thêm|Tạo|もっと検索|作成)", t, re.I)]
            if real:
                o.page.locator(OPTIONS).filter(has_text=re.compile(r"^\s*" + re.escape(real[0]) + r"\s*$")).first.click(timeout=3000)
                self._confirm_choice(name, real[0])
                return real[0]
            o.page.wait_for_timeout(150)
        inp.press("Escape")
        raise ToolError(f"{name}: the form offers no choice (its domain may depend on another field set later).", o.diagnose())

    def _select(self, w, name, value):
        sel = w.locator("select")
        if sel.count():
            opts = sel.first.evaluate("s => [...s.options].map(o => [o.value, o.text.trim()])")
            opts = [(v, t) for v, t in opts if v not in ("__None__", "false", "")]
            for v, t in opts:
                if norm(t) == norm(value) or v.strip('"') == str(value):
                    sel.first.select_option(value=v)
                    return
            raise ToolError(f"{name}: no option {value!r}. Options: {[t for _, t in opts if t]}", self.o.diagnose())
        if w.locator("input:not([type=radio]):not([type=checkbox])").count():      # Odoo 18-19 select menu
            return self._pick(w, name, value)
        radios = w.locator("label, .o_selection_badge, button")
        for i in range(radios.count()):
            if norm(radios.nth(i).inner_text()) == norm(value):
                radios.nth(i).click()
                return
        raise ToolError(f"{name}: no choice {value!r}.", self.o.diagnose())

    def _date(self, w, value, ftype):
        if isinstance(value, (dt.date, dt.datetime)):
            value = self.o.data.format_date(value, with_time=(ftype == "datetime")) if hasattr(self.o, "data") else value.isoformat()
        inp = w.locator("input").first
        inp.click()
        inp.fill(str(value))
        inp.press("Enter")
        self.o.page.keyboard.press("Escape")

    def upload(self, name, file_path):
        w = self.widget(name)
        w.locator("input[type=file]").first.set_input_files(str(file_path))
        self.o.settle()

    def fill_required(self, data, skip=()):
        """Fill every visible required field still empty with a valid value: first choice, or a run key for text. Returns what it set."""
        done = {}
        for _ in range(3):                                  # filling one can reveal others
            empty = self.o.page.evaluate("""() => [...document.querySelectorAll('.o_form_view .o_field_widget.o_required_modifier[name]')]
                .filter(e => (e.offsetWidth || e.offsetHeight) && !e.classList.contains('o_readonly_modifier'))
                .filter(e => { const i = e.querySelector('input:not([type=checkbox]),textarea,select'); return i ? (!i.value || i.value === 'false' || i.value === '__None__' || i.value === 'false') : !(e.innerText || '').trim(); })
                .map(e => e.getAttribute('name'))""")
            empty = [n for n in dict.fromkeys(empty) if n not in skip and n not in done]
            if not empty:
                break
            for name in empty:
                ftype = self._type(name)
                w = self.widget(name)
                cls = w.get_attribute("class") or ""
                if (w.locator("select").count() or ftype in ("many2one", "many2many", "selection")
                        or any(k in cls for k in ("o_field_many2one", "o_field_many2many", "o_field_selection", "o_field_radio"))):
                    value = self.first_choice(name, w)          # what the form itself offers: respects the field's domain
                    self.o.settle()
                    done[name] = value
                    continue
                if ftype in ("date", "datetime"):
                    value = data.date(0)
                elif ftype in ("integer", "float", "monetary"):
                    value = 1
                else:
                    value = data.key(name)
                self._set_one(name, value)
                self.o.settle()
                done[name] = value
        return done

    def save(self, expect_error=False):
        """Save. With expect_error=True the save must be refused; returns the message (checked at once: Odoo hides it after 2-3 s)."""
        o = self.o
        btn = o.visible(".o_form_button_save", o.page, timeout=1)
        if not btn:
            if expect_error:
                raise ToolError("No Save button: the form has no unsaved change.", o.diagnose())
            return                                           # nothing to save
        o.shot("Save", btn[:1])
        try:
            btn[0].click(timeout=3000)
        except Exception:                                   # an open suggestion list or tooltip covers it
            o.page.keyboard.press("Escape")
            o.settle(1)
            btn[0].click(timeout=3000, force=True)
        o.settle()
        end = time.time() + 4
        while time.time() < end:
            problem = o.page.evaluate("""() => { const v = e => !!(e.offsetWidth || e.offsetHeight);
                const n = [...document.querySelectorAll('.o_notification.border-danger, .o_notification_manager .bg-danger, .o_notification')].filter(v).map(e => e.innerText.trim());
                const d = [...document.querySelectorAll('.modal .modal-content')].filter(v).map(e => e.innerText.trim());
                const inv = [...document.querySelectorAll('.o_field_invalid')].map(e => e.getAttribute('name'));
                return {n, d, inv}; }""")
            saved = not o.visible(".o_form_button_save", o.page, timeout=0) and "/new" not in o.page.url
            if problem["d"] or problem["inv"] or (problem["n"] and not saved):
                text = " | ".join(problem["d"] + problem["n"]) or f"invalid fields: {problem['inv']}"
                if expect_error:
                    o.shot(f"Save refused: {text[:100]}", o.visible(".modal .modal-content, .o_notification, .o_field_invalid", o.page, timeout=0)[:3])
                    return text
                raise ToolError(f"Save was refused: {norm(text)[:300]}", o.diagnose())
            if saved:
                if expect_error:
                    raise ToolError("Save succeeded but the step expects it to be refused.", o.diagnose())
                return None
            o.page.wait_for_timeout(150)
        if expect_error:
            raise ToolError("Save neither succeeded nor showed a message.", o.diagnose())

    def discard(self):
        btn = self.o.visible(".o_form_button_cancel", self.o.page, timeout=1)
        if btn:
            btn[0].click()
            self.o.settle()
            dlg = self.o.visible(".modal .modal-footer .btn-primary", self.o.page, timeout=1)
            if dlg:
                dlg[0].click()
                self.o.settle()

    def record_id(self):
        m = re.search(r"/(\d+)(?:[/?#]|$)", self.o.page.url.split("#")[0]) or re.search(r"[#&]id=(\d+)", self.o.page.url)
        return int(m.group(1)) if m else None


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
