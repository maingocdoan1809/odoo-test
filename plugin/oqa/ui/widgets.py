import datetime as dt
import time
from . import js
from .errors import ANSWER_S, NO_ANSWER, SaveAccepted
from .field_reasons import explain_absent, why_hidden
from .totals import TOTALS, totals_cell
from .lines import CARDS, Lines, row_values
from .navigation import active_record_id
from .session import ToolError, norm
from .choices import Choices
from .special_fields import SpecialFields


class Form(Choices, SpecialFields):
    def __init__(self, o):
        self.o = o
        self.row = None                 # the table row being edited (set by lines.add): fields are looked up inside it
        self.row_table = None           # the x2many field of that row
        self.lines = Lines(self)

    def values(self):
        try:
            raw = self.o.page.evaluate(js.FORM_VALUES)
        except Exception:
            return {}
        return {k: (False if v in ("", None) else v) for k, v in raw.items()}

    def _why(self, name, mod=None):
        return why_hidden(self, name, mod)

    def widget(self, name, for_read=False):
        """The one visible widget of field `name` (in the top dialog if any). A field rendered twice: the visible, editable one."""
        root = self.row or self.o.scope()
        selector = f".o_field_widget[name='{name}']"
        totals_alias = for_read and self.row is None and root is self.o.page and name in TOTALS
        found = self.o.visible(selector, root, timeout=0) if totals_alias else self.o.visible(selector, root)
        if not found and totals_alias:
            total = totals_cell(self, name)
            if total is not None:
                return total
        if not found and self.row is None and root is self.o.page and self.o.notebook.reveal(name):   # on a closed tab
            found = self.o.visible(selector, root)
        if not found:
            if self.row is None and root is not self.o.page:
                raise ToolError(f"Field {name!r} is not visible in the active dialog.", self.o.diagnose())
            if self.row is None:
                self.o.intent.field(self.o, name, "invisible")      # a field the testcase requires, hidden by the view: FAIL
            explain_absent(self, name)
            if self.row is None:
                self.o.intent.absent(self.o, name)
            raise ToolError(f"Field {name!r} is not visible on this screen.{self._why(name, 'invisible')}", self.o.diagnose())
        if not for_read:
            editable = [w for w in found if "o_readonly_modifier" not in (w.get_attribute("class") or "")]
            if not editable:
                if self.row is None:
                    self.o.intent.field(self.o, name, "readonly")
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
        visual = self._read_visual(name, w, classes)
        if visual is not None:
            return visual
        table = w.locator(".o_list_view.o_field_x2many:visible")
        if table.count():
            return "\n".join(" ".join(row) for row in row_values(w))
        kanban = w.locator(".o_kanban_view.o_field_x2many:visible")
        if kanban.count():
            return "\n".join(norm(card.inner_text()) for card in w.locator(CARDS).all())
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
            self.set_field(name, value)
        filled = [w for name in values for w in self.o.visible(f".o_field_widget[name='{name}']", self.o.scope(), timeout=0)[:1]]
        if filled:
            self.o.shot(f"Set {', '.join(values)}", filled)

    def set_field(self, name, value, *, widget=None):
        self._set_one(name, value, widget=widget)
        self.o.settle()
        self._shadow("after_set", name, value)

    def _shadow(self, method, *args, **kwargs):
        shadow = getattr(self.o, "shadow", None)
        if shadow is not None and self.row is None:
            getattr(shadow, method)(*args, **kwargs)

    def _set_one(self, name, value, *, widget=None):
        o = self.o
        if not isinstance(value, (list, tuple)):
            try:
                current = norm(self.read(name, widget if widget is not None else self.widget(name, for_read=True)))
                wanted = norm(o.data.format_date(value) if type(value) is dt.date and hasattr(o, "data") else value)
                if wanted and current == wanted:
                    return
            except ToolError:
                pass
        w = self.widget(name) if widget is None else widget
        ftype = self._type(name)
        cls = w.get_attribute("class") or ""
        relation = ftype == "many2one" or "o_field_many2one" in cls
        if value is None:
            if relation:
                return self.clear_relation(name)
            select = w.locator("select")
            if select.count():
                empty = [option for option in select.first.locator("option").evaluate_all("nodes => nodes.map(n => n.value)")
                         if option in {"", "false", "__None__"}]
                if len(empty) == 1:
                    select.first.select_option(value=empty[0])
                    return
                raise ToolError(f"Field {name!r} has no unique empty option.", o.diagnose())
            if ftype in {"boolean", "many2many", "one2many", "selection"} or w.locator("input[type=checkbox]").count():
                raise ToolError(f"Field {name!r} cannot be cleared with null. Use its explicit widget operation.", o.diagnose())
            value = ""
        if isinstance(value, dict):
            if not relation or set(value) != {"label"} or not isinstance(value["label"], str) or not value["label"].strip():
                raise ToolError(f"Field {name!r} requires a semantic relation label.", o.diagnose())
            if w.locator("select").count():
                return self._select(w, name, value["label"])
            return self._pick(w, name, value["label"], exact_only=True)
        if "o_field_boolean_favorite" in cls.split():
            return self._set_favorite(w, value)
        if "o_field_color_picker" in cls.split():
            return self._set_color(name, w, value)
        if "o_field_selection_badge" in cls and o.control._choose_direct(w, name, value):
            return
        if w.locator("select").count():                    # many2one/selection drawn as a <select> (e.g. widget="selection")
            return self._select(w, name, value)
        if "o_field_selection" in cls and self._select_menu_choice(w, name, value) is not None:
            return
        if relation:
            return self._pick(w, name, value)
        if ftype in ("many2many",) or "o_field_many2many_tags" in cls:
            if value == "":                                # like emptying any other field: the default tags go away
                return self.clear_tags(name, w)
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
            w.locator(".o_priority_star").nth(int(value) - 1).click()
            return
        inp = w.locator("input:not([type=hidden]), textarea").first
        if not inp.count():
            raise ToolError(f"Field {name!r} ({ftype or 'unknown type'}) has no input to type in.", o.diagnose())
        inp.fill(str(value))
        inp.press("Tab")

    def clear_tags(self, name, widget=None):
        """Remove every tag of a many2many field, one × at a time."""
        o = self.o
        tags = (widget if widget is not None else self.widget(name)).locator(".o_tag:visible, .badge:visible")
        remove = tags.locator(".o_delete:visible")
        for _ in range(tags.count()):
            if not remove.count():
                raise ToolError(f"Cannot remove a tag from {name!r}.", o.diagnose())
            remove.first.click(timeout=3000)
            o.settle()
        if tags.count():
            raise ToolError(f"Could not clear all the tags from {name!r}.", o.diagnose())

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
                    self._shadow("followed", name)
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
                self._shadow("after_set", name, value)
                done[name] = value
        return done

    def save(self, expect_error=False, *, retry_obscured=True):
        """Save. With expect_error=True the save must be refused; returns the message (checked at once: Odoo hides it after 2-3 s)."""
        o = self.o
        scope = o.scope()
        in_modal = scope is not o.page
        btn = o.visible(".o_form_button_save", scope, timeout=1)
        if not btn:
            if expect_error:
                raise ToolError("No Save button: the form has no unsaved change.", o.diagnose())
            return                                           # nothing to save
        self._shadow("before_save", expect_error=expect_error)
        fixture = o.form_fixture()
        prior_notes = set(o.page.evaluate(
            "() => [...document.querySelectorAll('.o_notification')].filter(e => !!(e.offsetWidth || e.offsetHeight)).map(e => e.innerText.trim())"
        ) or [])
        o.shot("Save", btn[:1])
        form_dialog = scope.element_handle(timeout=1000) if in_modal else None
        o.sent = True
        try:
            btn[0].click(timeout=3000)
        except Exception:                                   # an open suggestion list or tooltip covers it
            if not retry_obscured:
                raise
            if not o.visible(".o_form_button_save", scope, timeout=0):
                pass
            else:
                o.page.keyboard.press("Escape")
                o.settle(1)
                if o.visible(".o_form_button_save", scope, timeout=0):
                    btn[0].click(timeout=3000, force=True)
        o.settle()
        started = time.time()
        busy = True
        while time.time() < started + 4 or busy and time.time() < started + ANSWER_S:
            busy = not o.quiet()                             # asked before the look below, so the last look is at a finished screen
            problem = o.page.evaluate("""formDialog => { const v = e => !!(e.offsetWidth || e.offsetHeight);
                const n = [...document.querySelectorAll('.o_notification')].filter(v).filter(e => !e.classList.contains('border-success') && !e.classList.contains('border-info') && !e.classList.contains('bg-success') && !e.classList.contains('bg-info')).map(e => e.innerText.trim());
                const danger = [...document.querySelectorAll('.o_notification')].filter(v)
                    .filter(e => e.classList.contains('border-danger') || e.querySelector('.o_notification_bar.bg-danger')).map(e => e.innerText.trim());
                const boxes = [...document.querySelectorAll('.modal:not(.o_inactive_modal) .modal-content')].filter(e => e !== formDialog && v(e));
                const d = boxes.map(e => e.innerText.trim());
                // Odoo's own error dialog, unless it says that nobody knows (a gateway timeout, an expired session)
                const errors = boxes.filter(e => e.classList.contains('o_error_dialog')
                    && !/NO_ANSWER/i.test(e.querySelector('.modal-title')?.innerText || '')).length;
                const inv = [...document.querySelectorAll('.o_field_invalid')].filter(v)
                    .map(e => e.closest('.o_field_widget[name]')?.getAttribute('name') || e.getAttribute('name'));
                const formSaveVisible = formDialog?.isConnected && [...formDialog.querySelectorAll('.o_form_button_save')].some(v);
                return {n, d, danger, errors, inv, formSaveVisible}; }""".replace("NO_ANSWER", NO_ANSWER), form_dialog)
            if in_modal:
                saved = not problem["formSaveVisible"]
            else:
                saved = not o.visible(".o_form_button_save", scope, timeout=0) and "/new" not in o.page.url
            dialogs = list(filter(None, problem["d"]))
            notifications = [t for t in filter(None, problem["n"]) if t not in prior_notes]
            if dialogs or problem["inv"] or (notifications and not saved):
                fields = ", ".join(dict.fromkeys(filter(None, problem["inv"])))
                invalid = [f"Invalid fields: {fields}" if fields else "Invalid fields are highlighted"] if problem["inv"] else []
                text = " | ".join(dict.fromkeys(invalid + dialogs + notifications))
                if expect_error:
                    o.shot(f"Save refused: {text[:100]}", o.visible(f"{js.MODAL}, .o_notification, .o_field_invalid", o.page, timeout=0)[:3])
                    return text
                if problem["inv"] or problem.get("errors") or any(t not in prior_notes for t in problem.get("danger", ())):
                    raise ToolError(f"Save was refused by Odoo: {norm(text)[:300]}", o.diagnose())
                raise ToolError(f"A message opened instead of the save: {norm(text)[:300]}", o.diagnose())
            if saved:
                self._shadow("reset")
                o.remember_saved_fixture(fixture)
                if expect_error:
                    raise SaveAccepted("Save succeeded but the step expects it to be refused.", o.diagnose())
                return None
            time.sleep(0.15)
        diagnosis = o.diagnose()
        if not retry_obscured:
            diagnosis = {**diagnosis, "code": "WRITE_OUTCOME_UNKNOWN"}
        raise ToolError("Save neither succeeded nor showed a message.", diagnosis)

    def discard(self):
        self._shadow("reset")
        btn = self.o.visible(".o_form_button_cancel", self.o.page, timeout=1)
        if btn:
            btn[0].click()
            self.o.settle()
            dlg = self.o.visible(".modal .modal-footer .btn-primary", self.o.page, timeout=1)
            if dlg:
                dlg[0].click()
                self.o.settle()

    def record_id(self):
        return active_record_id(self.o.page.url)
