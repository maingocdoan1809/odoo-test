import datetime as dt
import re
import time

from .. import OqaError
from ..odoo import meta
from . import js
from .errors import FixtureNeeded
from .lines import CARDS, Lines, row_values
from .session import FIND_S, ToolError, norm
from .special_fields import SpecialFields
OPTIONS = (".o-autocomplete--dropdown-menu .o-autocomplete--dropdown-item, .ui-autocomplete li, .o-autocomplete .dropdown-menu li, "
           ".o-overlay-container .o_popover [role=menuitem], .o-overlay-container [role=option], .o_select_menu_menu .o_select_menu_item, "
           ".o-dropdown--menu .o_select_menu_item")
class Form(SpecialFields):
    def __init__(self, o):
        self.o = o
        self.row = None                 # the table row being edited (set by lines.add): fields are looked up inside it
        self.lines = Lines(self)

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
        root = self.row or self.o.scope()
        found = self.o.visible(f".o_field_widget[name='{name}']", root)
        if not found and root is not self.o.page and not self.row:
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

    def read(self, name, w=None):
        w = w or self.widget(name, for_read=True)
        classes = (w.get_attribute("class") or "").split()
        if "o_field_statinfo" in classes:
            value = w.locator(".o_stat_value:visible")
            if value.count():
                return value.first.inner_text()
        table = w.locator(".o_list_view.o_field_x2many:visible")
        if table.count():
            return "\n".join(" ".join(row) for row in row_values(w))
        kanban = w.locator(".o_kanban_view.o_field_x2many:visible")
        if kanban.count():
            return "\n".join(norm(card.inner_text()) for card in w.locator(CARDS).all())
        if "o_field_statusbar" in classes:
            current = w.locator(".o_arrow_button_current:visible, [aria-current=step]:visible")
            if current.count():
                return current.first.inner_text()
        cb = w.locator("input[type=checkbox]")
        if cb.count():
            return "True" if cb.first.is_checked() else "False"
        sel = w.locator("select")
        if sel.count():
            return sel.first.evaluate("s => s.options[s.selectedIndex] && s.value !== '__None__' && s.value !== 'false' ? s.options[s.selectedIndex].text : ''")
        badge = w.locator(".o_tag, .badge")
        if badge.count():
            return ", ".join(norm(text) for text in badge.all_inner_texts())
        radio = w.locator("input[type=radio]:checked")
        if radio.count():
            return norm(radio.first.locator("xpath=..").inner_text())
        inp = w.locator("input:not([type=hidden]), textarea")
        if inp.count() and inp.first.is_visible():
            v = inp.first.input_value()
            return "" if v in ("__None__", "false") else v
        if {"o_field_date", "o_field_datetime"} & set(classes):
            date = w.locator("[data-tooltip]:visible").first
            if date.count():
                return date.get_attribute("data-tooltip") or date.inner_text()
        return w.inner_text()

    def value(self, name):
        v = norm(self.read(name))
        self.o.log["observed"].append(v)
        return v

    def set(self, **values):
        for name, value in values.items():
            self._set_one(name, value)
            self.o.settle()

    def _set_one(self, name, value):
        o = self.o
        if not isinstance(value, (list, tuple)):
            try:
                current = norm(self.read(name, self.widget(name, for_read=True)))
                wanted = norm(o.data.format_date(value) if type(value) is dt.date and hasattr(o, "data") else value)
                if wanted and current == wanted:
                    return
            except ToolError:
                pass
        w = self.widget(name)
        ftype = self._type(name)
        cls = w.get_attribute("class") or ""
        if w.locator("select").count():                    # many2one/selection drawn as a <select> (e.g. widget="selection")
            return self._select(w, name, value)
        if "o_field_selection" in cls and self._select_menu_choice(w, name, value) is not None:
            return
        if ftype == "many2one" or "o_field_many2one" in cls:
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

    def _options(self):
        entries = self.o.page.locator(OPTIONS).evaluate_all(
            "els => els.filter(e => (e.offsetWidth || e.offsetHeight) && !e.querySelector('.o_loading')).map(e => [(e.innerText || '').trim().replace(/\\s+/g, ' '), e.className])")
        return [text for text, cls in entries if text and text != "__None__" and "o_m2o_dropdown_option" not in cls
                and not re.match(r"^(Search More|Create|Start typing|Tìm thêm|Tạo|もっと検索|作成)", text, re.I)]

    def _click_option(self, text):
        pattern = r"\s+".join(re.escape(word) for word in text.split())
        self.o.page.locator(OPTIONS).filter(has_text=re.compile(r"^\s*" + pattern + r"\s*$")).first.click(timeout=3000)

    def _pick(self, w, name, value, *, exact_only=False):
        """Type, then choose Odoo's own suggestion: the exact text, or the only one that contains it. The list re-renders while
        Odoo searches, so it is read in one go and clicked by text."""
        o = self.o
        inp = w.locator("input").first
        inp.click()
        inp.fill(str(value))
        want = norm(value)
        end = time.time() + FIND_S
        real = []
        while time.time() < end:
            o.settle(1)
            real = self._options()
            exact = [t for t in real if t == want] or [t for t in real if norm(t.replace(",", " ")) == norm(want.replace(",", " "))]
            if len(exact) > 1:
                inp.press("Escape")
                raise ToolError(f"{name}: {len(exact)} options have the same label {want!r}. Use a unique reference.", o.diagnose())
            choice = exact[0] if exact else None
            if choice is None and not exact_only and len(real) == 1 and want.lower() in real[0].lower():
                choice = real[0]
            if choice is not None:
                self._click_option(choice)
                self._confirm_choice(name, choice)
                return
            if len(real) > 1 and time.time() > end - 1:
                inp.press("Escape")
                raise ToolError(f"{name}: {len(real)} choices match {value!r}: {real[:8]}. Give the exact text.", o.diagnose())
            o.page.wait_for_timeout(150)
        inp.press("Escape")
        raise ToolError(f"{name}: no choice matches {value!r} (offered: {real[:8]}).", o.diagnose())

    def _confirm_choice(self, name, choice):
        end = time.time() + FIND_S
        got, wanted = "", norm(choice.replace(",", " "))
        while time.time() < end:
            self.o.settle(1)
            try:
                got = norm(self.read(name, self.widget(name, for_read=True)))
            except ToolError:
                return                                       # the field disappeared after the onchange: nothing to compare
            actual = norm(got.replace(",", " "))
            if actual and (wanted in actual or actual in wanted):
                return
            self.o.page.wait_for_timeout(150)
        raise ToolError(f"{name}: chose {choice!r} but the field shows {got!r} afterwards.", self.o.diagnose())

    def first_choice(self, name, w=None):
        """Choose the first real option the form offers for a many2one / selection (Odoo 16-19 widgets). Returns its text."""
        o = self.o
        w = w or self.widget(name)
        current = norm(self.read(name, w))
        if current:                                         # a default is already a valid choice; re-clicking it can clear it (Odoo 19)
            return current
        if "o_field_selection" in (w.get_attribute("class") or ""):
            label = self._select_menu_choice(w, name)
            if label is not None:
                return label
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
            real = self._options()
            if real:
                self._click_option(real[0])
                self._confirm_choice(name, real[0])
                return real[0]
            o.page.wait_for_timeout(150)
        inp.press("Escape")
        name_hint, reason = self._lookup_first(name)
        if name_hint:
            self._pick(w, name, name_hint)
            return name_hint
        raise ToolError(f"{name}: no selectable option with the current form values. {reason}", o.diagnose())

    def _lookup_first(self, name):
        o = self.o
        form = (o._form_meta() or {}).get("fields", [])
        try:
            info = o.rpc.fields(o.model).get(name, {}) if o.model else {}
            field = next((f for f in form if f["name"] == name), info)
            domain, rel = field.get("domain") or info.get("domain") or [], field.get("relation") or info.get("relation")
            if not rel:
                return None, "Check the fields that control this widget."
            lookup = meta.literal_domain(domain)
            if lookup is None:
                return None, meta.domain_hint(domain, self.values(), form)
            rows = o.rpc.search_read(rel, lookup, ["display_name"], limit=1)
        except OqaError as e:
            return None, f"Read-only lookup did not complete: {e}"
        if not rows:
            raise FixtureNeeded(o, rel, lookup, field=name)
        return rows[0]["display_name"], ""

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
        radios = [(item, norm(item.inner_text())) for item in w.locator(":is(label, .o_selection_badge, button):visible").all()]
        for item, label in radios:
            if label == norm(value):
                self.o._click_target(item)
                return
        raise ToolError(f"{name}: no choice {value!r}. Options: {[label for _, label in radios if label]}", self.o.diagnose())

    def _date(self, w, value, ftype):
        if isinstance(value, (str, dt.date)) and hasattr(self.o, "data"):
            try:
                value = self.o.data.format_date(value, with_time=(ftype == "datetime"))
            except ValueError:
                pass  # The date picker also accepts localized shorthand and tests may check invalid input.
        elif isinstance(value, dt.date):
            value = value.isoformat()
        inp = w.locator("input:visible").first
        if not inp.count():
            button = w.locator("button[data-field]:visible").first
            if button.count():
                self.o._click_target(button)
        inp.click(timeout=3000)
        inp.fill(str(value))
        inp.press("Enter")
        self.o.page.keyboard.press("Escape")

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
        fixture = o.form_fixture()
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
                o.remember_saved_fixture(fixture)
                if expect_error:
                    raise ToolError("Save succeeded but the step expects it to be refused.", o.diagnose())
                return None
            o.page.wait_for_timeout(150)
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
