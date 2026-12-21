"""Raw data of the open record, read from Odoo's developer-mode menu (Odoo 19: the bug menu's "Data" and "Metadata").

"Data" shows the record as JSON exactly as the server returns it (many2one as [id, name], empty as false, selection as its
key). "Metadata" shows the id, XML id, creator and modification dates. Both are read on the screen, so they are evidence.
"""
import json
import re

from .errors import ExpectFailed, ToolError, norm

MANAGER = ".o_debug_manager"
ITEM = ".o-dropdown--menu .dropdown-item"
DIALOG = ".modal:not(.o_inactive_modal) .modal-content"
_MISSING = object()
LABELS = {"data": r"(?:View )?(?:Raw )?Data|データを表示|データ|Xem dữ liệu|Dữ liệu",
          "metadata": r"(?:View )?Metadata|メタデータを表示|メタデータ|Xem siêu dữ liệu|Siêu dữ liệu"}


_HIGHLIGHT_LINE = """(el, key) => {
    const text = el.innerText || '';
    const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const needle = '"' + key + '":';
    let found = false;
    const html = text.split('\\n').map(line => {
        if (!found && line.trimStart().startsWith(needle)) {
            found = true;
            return '<mark data-oqa-raw="1" style="background:#fff3b0;outline:3px solid #d92d20;color:#111;font-weight:700;padding:2px 5px;border-radius:3px;">' + esc(line) + '</mark>';
        }
        return esc(line);
    }).join('\\n');
    if (found) {
        el.innerHTML = html;
        const mark = el.querySelector('mark[data-oqa-raw="1"]');
        if (mark) mark.scrollIntoView({block: 'center', inline: 'nearest'});
    }
    return found;
}"""


class DebugData:
    """o.debug_data"""

    def __init__(self, o):
        self.o = o

    def _open(self, which):
        o = self.o
        if o.scope() is not o.page:
            raise ToolError("Close the open dialog first: the developer menu belongs to the main screen.", o.diagnose())
        buttons = o.visible(f"{MANAGER} button", o.page, timeout=1)
        if not buttons:
            raise ToolError("Developer mode is off: call o.control.debug(True) on the record first (and o.control.debug(False) after).",
                            o.diagnose())
        o._click_target(buttons[0])
        items = o.visible(ITEM, o.page)
        pick = [i for i in items if re.fullmatch(LABELS[which], norm(i.inner_text()), re.I)]
        if len(pick) != 1:
            raise ToolError(f"The developer menu has no unique {which!r} entry. Entries: {[norm(i.inner_text()) for i in items]}",
                            o.diagnose())
        o._click_target(pick[0])
        dialogs = o.visible(DIALOG, o.page)
        if len(dialogs) != 1:
            raise ToolError(f"The {which} dialog did not open.", o.diagnose())
        return dialogs[0]

    def _close(self, dialog):
        o = self.o
        button = o.visible(".btn-close", dialog, timeout=1)
        if button:
            o._click_target(button[0])
        o.settle()

    def raw(self, *, highlight=None, caption=None):
        """The saved record as the server holds it: {field: value}. If `highlight` is set, scroll to and highlight that key."""
        dialog = self._open("data")
        try:
            pre = dialog.locator("pre").first
            text = pre.inner_text()
            try:
                parsed = json.loads(text)
            except ValueError:
                self.o.shot("Developer mode: record data", [dialog], ok=False)
                raise ToolError("The record data dialog did not hold readable JSON.", self.o.diagnose())
            highlighted = False
            if highlight:
                try:
                    highlighted = bool(pre.evaluate(_HIGHLIGHT_LINE, highlight))
                    self.o.page.wait_for_timeout(80)
                except Exception:
                    highlighted = False
            label = caption or (f"Developer mode: record data ({highlight})" if highlight else "Developer mode: record data")
            self.o.shot(label, () if highlighted else [dialog])
            return parsed
        finally:
            self._close(dialog)

    def metadata(self):
        """{'ID': '43181', 'XML ID': ..., 'No Update': 'false', 'Creation User': ..., ...} as the dialog labels them."""
        dialog = self._open("metadata")
        try:
            rows = dialog.locator("tr").evaluate_all("rows => rows.map(r => [r.querySelector('th')?.innerText || '', r.querySelector('td')?.innerText || ''])")
            self.o.shot("Developer mode: record metadata", [dialog])
            return {norm(k).rstrip(":"): norm(v) for k, v in rows if k}
        finally:
            self._close(dialog)

    def mode(self):
        """'debug' when Odoo's developer mode is on, else 'normal': the tooltips differ between the two."""
        return "debug" if self.o.visible(f"{MANAGER} button", self.o.page, timeout=0) else "normal"

    def _need_mode(self, mode):
        if mode not in (None, "normal", "debug"):
            raise ToolError("mode is 'normal' or 'debug'.")
        if mode and self.mode() != mode:
            raise ToolError(f"The check needs Odoo's {mode} mode but the screen is in {self.mode()} mode: "
                            f"call o.control.debug({mode == 'debug'}) first.", self.o.diagnose())

    def field_info(self, field, *, mode=None):
        """The tooltip data of a field's label, read from the label's data-tooltip-info (not by hovering).
        Normal mode: only fields that have help text show the "?" and the data is just {'help': ...}.
        Developer mode: every field shows it, and the data adds name, label, type, widget, domain, invisible, readonly, required,
        resModel (`help` only when the field has one). {} when the label shows no "?". The result always has 'mode'."""
        o = self.o
        self._need_mode(mode)
        labels = o.scope().locator("label[for]").evaluate_all(
            """ls => ls.map(l => ({for: l.getAttribute('for'), info: l.querySelector('sup[data-tooltip-info]')?.getAttribute('data-tooltip-info') || ''}))""")
        mine = [x for x in labels if re.fullmatch(rf"{re.escape(field)}_\d+", x["for"] or "")]
        if not mine:
            raise ToolError(f"No label for field {field!r} on this screen.", o.diagnose())
        if not mine[0]["info"]:
            return {"mode": self.mode()}
        try:
            data = json.loads(mine[0]["info"])
        except ValueError:
            raise ToolError(f"The tooltip of {field!r} is not readable JSON.", o.diagnose())
        return {**{k: v for k, v in data.items() if k != "field"}, **(data.get("field") or {}), "mode": self.mode()}

    def field_help(self, field, *, mode=None):
        """The help text shown by the "?" next to the label of `field`, or None."""
        return self.field_info(field, mode=mode).get("help")

    def expect_help(self, field, *, equals=None, contains=None, mode=None):
        """Compare the help text of a field's tooltip. equals=None and contains=None checks that the field has no help text:
        in normal mode that means no "?" at all, in developer mode a "?" without help. Pass mode="normal" for what a user sees,
        mode="debug" when the testcase is about developer mode; the check refuses to run in the other mode."""
        help_text = self.field_help(field, mode=mode)
        if equals is None and contains is None:
            ok, expected = help_text is None, "no help text"
        elif contains is not None:
            ok, expected = help_text is not None and norm(contains).lower() in norm(help_text).lower(), f"help containing {contains!r}"
        else:
            ok, expected = help_text is not None and norm(help_text) == norm(equals), f"help {equals!r}"
        detail = f"Tooltip of {field} ({self.mode()} mode): expected {expected}, got {help_text!r}"
        if not ok:
            self.o.shot(detail, [], ok=False)
            raise ExpectFailed(detail, equals if contains is None else contains, help_text)
        self.o._check(f"help {field}", detail, [])
        return help_text

    def expect_tooltip(self, field, *, equals=None, contains=None, mode=None):
        """Hover the field's label/'?' icon, wait for the visible `.o-tooltip` popup, screenshot BOTH label and tooltip, and assert text."""
        o = self.o
        self._need_mode(mode)
        labels = o.scope().locator("label[for]")
        target = None
        for idx in range(labels.count()):
            lbl = labels.nth(idx)
            for_attr = lbl.get_attribute("for") or ""
            if re.fullmatch(rf"{re.escape(field)}_\d+", for_attr):
                sup = lbl.locator("sup[data-tooltip-info]")
                target = sup.first if sup.count() else lbl
                break
        if target is None:
            raise ToolError(f"No label for field {field!r} on this screen.", o.diagnose())
        target.scroll_into_view_if_needed()
        target.hover()
        tips = o.visible(".o-tooltip, .tooltip", o.page, timeout=3)
        shown = norm(tips[0].inner_text()) if tips else ""
        if not shown:
            shown = norm(self.field_help(field, mode=mode) or "")
        if equals is None and contains is None:
            ok, expected = bool(shown), "visible tooltip text"
        elif contains is not None:
            ok, expected = norm(contains).lower() in shown.lower(), f"tooltip containing {contains!r}"
        else:
            ok, expected = shown == norm(equals), f"tooltip {equals!r}"
        detail = f"Visible tooltip of {field}: expected {expected}, got {shown!r}"
        targets = [target, *tips[:1]]
        if not ok:
            o.shot(detail, targets, ok=False)
            raise ExpectFailed(detail, equals if contains is None else contains, shown)
        o._check(f"tooltip {field}", detail, targets)
        return shown

    def expect(self, field, *, equals=_MISSING, contains=None):
        """Compare one field of the raw record. A many2one is [id, name]: use contains="name" to check the name part.
        An empty field is False in the raw data: equals=False."""
        if equals is _MISSING and contains is None:
            raise ToolError("expect_record_data needs equals=... or contains=...")
        data = self.raw(highlight=field, caption=f"Raw data {field}")
        if field not in data:
            raise ExpectFailed(f"Raw data has no field {field!r}.", field, sorted(data)[:12])
        actual = data[field]
        shown = json.dumps(actual, ensure_ascii=False)
        if contains is not None:
            ok = norm(contains).lower() in norm(shown).lower()
            expected = f"contains {contains!r}"
        else:
            ok = actual == equals
            expected = f"equal to {equals!r}"
        detail = f"Raw data {field}: expected {expected}, got {shown[:200]}"
        if not ok:
            raise ExpectFailed(detail, equals if contains is None else contains, actual)
        self.o._check(f"raw {field}", detail, [], screenshot=False)
        return actual
