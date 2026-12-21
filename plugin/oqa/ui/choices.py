import datetime as dt
import re
import time

from .. import OqaError
from ..odoo import meta
from . import js
from .date_ranges import PICKER
from .errors import FixtureNeeded
from .field_reasons import never_created, selection_label
from .session import FIND_S, ToolError, norm


class Choices:
    """Form mixin: choosing options of many2one / selection fields and typing dates. Needs Form's widget, read, values."""

    def _options(self):
        entries = self.o.page.locator(js.FORM_OPTIONS).evaluate_all(
            "els => els.filter(e => (e.offsetWidth || e.offsetHeight) && !e.querySelector('.o_loading')).map(e => [(e.innerText || '').trim().replace(/\\s+/g, ' '), e.className])")
        return [text for text, cls in entries if text and text != "__None__"
                and not any(part in cls for part in ("o_m2o_dropdown_option", "o_m2o_no_result", "o_m2o_start_typing"))
                and not re.match(r"^(Search More|Create|Start typing|Tìm thêm|Tạo|もっと検索|作成)", text, re.I)]

    def _click_option(self, text):
        pattern = r"\s+".join(re.escape(word) for word in text.split())
        options = self.o.page.locator(f":is({js.FORM_OPTIONS}):visible")
        options.filter(has_text=re.compile(r"^\s*" + pattern + r"\s*$")).first.click(timeout=3000)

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
                self._confirm_choice(name, choice, w)
                return
            if len(real) > 1 and time.time() > end - 1:
                inp.press("Escape")
                raise ToolError(f"{name}: {len(real)} choices match {value!r}: {real[:8]}. Give the exact text.", o.diagnose())
            o.page.wait_for_timeout(150)
        inp.press("Escape")
        if not real:
            never_created(self, name, value)
        raise ToolError(f"{name}: no choice matches {value!r} (offered: {real[:8]}).", o.diagnose())

    def _confirm_choice(self, name, choice, widget):
        end = time.time() + FIND_S
        got, wanted = "", norm(choice.replace(",", " "))
        while time.time() < end:
            self.o.settle(1)
            if not widget.is_visible():
                return
            try:
                got = norm(self.read(name, widget))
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
            self._confirm_choice(name, opts[0][1], w)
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
                self._confirm_choice(name, real[0], w)
                return real[0]
            o.page.wait_for_timeout(150)
        inp.press("Escape")
        candidates, reason = self._lookup_first(name)
        last_err = None
        for cand in candidates[:5]:
            try:
                self._pick(w, name, cand)
                return cand
            except ToolError as e:
                last_err = e
                inp.press("Escape")
        if last_err is not None:
            raise last_err
        raise ToolError(f"{name}: no selectable option with the current form values. {reason}", o.diagnose())

    def _lookup_first(self, name):
        o = self.o
        form = (o._form_meta() or {}).get("fields", [])
        try:
            info = o.rpc.fields(o.model).get(name, {}) if o.model else {}
            field = next((f for f in form if f["name"] == name), info)
            domain, rel = field.get("domain") or info.get("domain") or [], field.get("relation") or info.get("relation")
            if not rel:
                return [], "Check the fields that control this widget."
            lookup = meta.literal_domain(domain)
            if lookup is None:
                return [], meta.domain_hint(domain, self.values(), form)
            rows = o.rpc.search_read(rel, lookup, ["display_name"], limit=20)
        except OqaError as e:
            return [], f"Read-only lookup did not complete: {e}"
        if not rows:
            raise FixtureNeeded(o, rel, lookup, field=name)
        seen, names = set(), []
        for r in rows:
            t = norm(r.get("display_name") or "")
            if t and t not in seen:
                seen.add(t)
                names.append(t)
        names.sort(key=lambda t: (len(t) < 4, -len(t)))
        return names, ""

    def _select(self, w, name, value):
        value = selection_label(self, name, value)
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
                button.focus(timeout=3000)  # Odoo 19 renders its date input on focus.
        inp.fill(str(value), timeout=3000)
        open_pickers = self.o.visible(PICKER, self.o.page, timeout=0)
        inp.press("Enter")
        from playwright.sync_api import TimeoutError as BrowserTimeout
        for picker in open_pickers:
            try:
                picker.wait_for(state="hidden", timeout=1000)
            except BrowserTimeout:
                if self.o.visible(PICKER, self.o.page, timeout=0):
                    inp.press("Escape")
                try:
                    picker.wait_for(state="hidden", timeout=2000)
                except BrowserTimeout as exc:
                    raise ToolError(f"Date picker did not close after entering {value!r}.", self.o.diagnose()) from exc
