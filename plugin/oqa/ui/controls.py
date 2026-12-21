"""Small, semantic browser operations for composing a path through an Odoo view."""
import re

from .downloads import capture_download
from .errors import ToolError, norm
from .js import FORM_OPTIONS, LIST_RECORDS
from .labeled_inputs import LabeledInputs
from .navigation import Navigation

_CLICKABLE = {
    "button": "button, [role=button], a.btn",
    "link": "a, [role=link]",
    "tab": "[role=tab]",
    "menuitem": "[role=menuitem], .dropdown-item",
}
DIALOG_SECTIONS = {"header": ".modal-header", "body": ".modal-body", "footer": ".modal-footer"}
_INPUT = "input:not([type=hidden], [type=file], [type=checkbox], [type=radio]), textarea"


def matches_label(item, want):
    return bool(want) and want in {
        norm(item.get_attribute("aria-label")).casefold(),
        norm(item.get_attribute("title")).casefold(),
        norm(item.inner_text()).casefold(),
    }


def matching_labels(locator, want):
    """Read all labels in one browser round trip, including on lists with hundreds of row buttons."""
    if not want:
        return []
    labels = locator.evaluate_all("""items => items.map(item => [
        item.getAttribute('aria-label'), item.getAttribute('title'), item.innerText
    ])""")
    indices = [i for i, values in enumerate(labels) if any(norm(value).casefold() == want for value in values)]
    # A rerender can move a button between the batch read and resolving its position.
    if len(indices) == 1 and not matches_label(locator.nth(indices[0]), want):
        raise ToolError("Button moved during lookup and is not visible at its previous position.")
    return [locator.nth(i) for i in indices]


def matching_buttons(o, root, *, name=None, label=None, dialog=False, section=None, timeout=None):
    """Use the same visible targets for clicking and for checking a previously repaired locator."""
    wait = {} if timeout is None else {"timeout": timeout}
    if name:
        return o.visible(o._button_selector(name, tabs=True), root, **wait)
    if dialog:
        selector = f"{DIALOG_SECTIONS[section]} button" if section else "button"
    else:
        selector = "button, a.btn, .dropdown-item, [role=tab]"
    want = norm(label).casefold()
    found = o.visible(selector, root, matching_label=want, **wait)
    if not found and not dialog:
        links = "a[role=button], .o_field_x2many_list_row_add > a, .o_form_button_create"
        found = o.visible(links, root, matching_label=want, **wait)
    return found


def button_context(o, op, before, after):
    """A reusable target must be unique, enabled, and on an identifiable Odoo screen."""
    from .location import WHERE_JS

    location = o.page.evaluate(WHERE_JS)
    action = location.get("action") or o.action_xmlid
    dialog = location.get("dialog")
    if not action or not location.get("model") or not location.get("view") or dialog == "dialog":
        return None
    if op == "dialog.click" and (not dialog or after.get("section") not in (None, *DIALOG_SECTIONS)):
        return None
    root = o.scope()
    if bool(dialog) != (root is not o.page):
        return None

    def candidates(args):
        return matching_buttons(o, root, name=args.get("name"), label=args.get("label"), dialog=op == "dialog.click",
                                section=args.get("section"), timeout=0)

    if candidates(before):
        return None
    found = candidates(after)
    if len(found) != 1 or not found[0].is_enabled() or found[0].get_attribute("aria-disabled") == "true":
        return None
    button = found[0]
    return {"action": action, "model": location["model"], "view": location["view"], "dialog": dialog,
            "name": button.get_attribute("name"), "label": norm(button.inner_text()),
            "title": button.get_attribute("title"), "aria": button.get_attribute("aria-label")}


def click_target(page, target):
    """Click after clearing a tooltip or toast that intercepts pointer events."""
    from contextlib import suppress
    from playwright.sync_api import TimeoutError as BrowserTimeout

    tooltip = page.locator(".o-tooltip:visible")
    if tooltip.count():
        page.mouse.move(0, 0)
        with suppress(BrowserTimeout):
            tooltip.first.wait_for(state="hidden", timeout=1500)
    try:
        target.click(timeout=3000)
    except BrowserTimeout as exc:
        msg = str(exc)
        if "intercepts pointer events" not in msg or "performing click action" in msg:
            raise
        if "o-tooltip" in msg:
            page.mouse.move(0, 0)
            with suppress(BrowserTimeout):
                tooltip.first.wait_for(state="hidden", timeout=1500)
        elif "o_notification" in msg:
            close = page.locator(".o_notification:visible .o_notification_close")
            if close.count():
                with suppress(Exception):
                    close.first.click(timeout=1000)
            else:
                with suppress(BrowserTimeout):
                    page.locator(".o_notification:visible").first.wait_for(state="hidden", timeout=2500)
        else:
            raise
        target.click(timeout=3000)


class Controls(LabeledInputs, Navigation):
    def __init__(self, o):
        self.o = o

    def action_items(self):
        """Read labels and availability from the active form or list Actions menu."""
        from .js import ACTIONS_TOGGLE

        o = self.o
        toggles = o._actions_toggle()
        if len(toggles) != 1:
            raise ToolError("No unique Actions menu on this screen.", o.diagnose())
        toggle = toggles[0]
        opened = toggle.get_attribute("aria-expanded") != "true"
        try:
            o._open_actions()
            menus = o.visible(".o-dropdown--menu, .dropdown-menu", o.page)
            if len(menus) != 1:
                raise ToolError("Expected one open Actions menu.", o.diagnose())
            return [{"label": norm(item.inner_text()), "enabled": self._enabled(item)}
                    for item in o.visible(".dropdown-item", menus[0], timeout=0) if norm(item.inner_text())]
        finally:
            if opened and toggle.get_attribute("aria-expanded") == "true":
                o._click_target(toggle)

    def _root(self, scope):
        o = self.o
        active = o.scope()
        if scope == "active":
            return active
        if scope == "dialog" and active is not o.page:
            return active
        selector = {"form": ".o_form_view", "toolbar": ".o_control_panel"}.get(scope)
        if active is not o.page and scope.startswith("dialog_"):
            selector = DIALOG_SECTIONS.get(scope.removeprefix("dialog_"))
        roots = o.visible(selector, active, timeout=0) if selector else []
        if len(roots) != 1:
            raise ToolError(f"No unique {scope!r} scope in the active Odoo view.", o.diagnose())
        return roots[0]

    def _matches(self, label, scope, role):
        o = self.o
        if role not in _CLICKABLE:
            raise ToolError(f"Unsupported control role {role!r}.")
        want = norm(label).casefold()
        candidates = o.visible(_CLICKABLE[role], self._root(scope), timeout=0)
        return [item for item in candidates if matches_label(item, want)]

    @staticmethod
    def _enabled(item):
        return item.is_enabled() and item.get_attribute("aria-disabled") != "true"

    def _target(self, label, scope, role):
        matches = [item for item in self._matches(label, scope, role) if self._enabled(item)]
        if len(matches) != 1:
            hint = " Try dialog_header, dialog_body or dialog_footer to disambiguate." if len(matches) > 1 and scope == "dialog" else ""
            raise ToolError(f"Found {len(matches)} enabled {role} controls named {label!r} in {scope}.{hint}", self.o.diagnose())
        return matches[0]

    def state(self, label, *, scope="active", role="button"):
        """Inspect a visible control even when it is disabled."""
        return self._state(label, scope, role)[0]

    def _state(self, label, scope, role):
        matches = self._matches(label, scope, role)
        if len(matches) > 1:
            raise ToolError(f"Found {len(matches)} visible {role} controls named {label!r} in {scope}.",
                            self.o.diagnose())
        enabled = self._enabled(matches[0]) if matches else None
        return {"visible": bool(matches), "enabled": enabled}, matches

    def click(self, label, *, scope="active", role="button"):
        """Click one enabled control by exact visible label, title, or aria-label."""
        target = self._target(label, scope, role)
        self.o.shot(f"Click {label} ({scope})", [target])
        self.o._click_target(target)
        self.o.settle()

    def download(self, label, *, scope="active", role="button"):
        """Click a named control and save the browser-delivered file."""
        target = self._target(label, scope, role)
        return capture_download(self.o, target, f"Download via {label}")

    def inspect(self, label, *, scope="active", role="button"):
        """Locate an enabled control and report whether it opens a menu."""
        target = self._target(label, scope, role)
        return {"label": label, "scope": scope, "role": role,
                "expanded": target.get_attribute("aria-expanded")}

    def _field(self, field):
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", field):
            raise ToolError(f"Invalid technical field name {field!r}.")
        o = self.o
        found = o.visible(f".o_field_widget[name='{field}']:not(.o_readonly_modifier)", self._field_scope(), timeout=0)
        if len(found) != 1:
            raise ToolError(f"Found {len(found)} editable widgets for {field!r} in the active view.", o.diagnose())
        return found[0]

    def _field_scope(self):
        o = self.o
        active = o.scope()
        if active is o.page:
            row = active.locator(f"{LIST_RECORDS}.o_selected_row:visible")
            if row.count() == 1:
                return row.first
        return active

    def _input(self, field):
        inputs = self.o.visible(_INPUT, self._field(field), timeout=0)
        if len(inputs) != 1 or not inputs[0].is_editable():
            raise ToolError(f"Field {field!r} has no unique editable text input.", self.o.diagnose())
        return inputs[0]

    def fill(self, field, value):
        """Replace text in one active field. Use press to leave the input when needed."""
        self._input(field).fill(str(value), timeout=3000)
        self.o.settle()

    def press(self, field, key):
        """Send a single keyboard action to one active field."""
        if key not in {"Tab", "Escape", "ArrowUp", "ArrowDown", "Enter"}:
            raise ToolError(f"Unsupported field key {key!r}.")
        self._input(field).press(key, timeout=3000)
        self.o.settle()

    def choose(self, field, label):
        """Choose a rendered option by its label on the active widget."""
        widget = self._field(field)
        form = self.o.form
        if form._select_menu_choice(widget, field, label) is not None:
            return
        if self._choose_direct(widget, field, label):
            return
        if widget.locator("select:visible").count() == 1:
            form._select(widget, field, label)
        else:
            self._input(field)
            form._pick(widget, field, label, exact_only=True)
        self.o.settle()

    def _choose_direct(self, widget, field, label):
        choices = self._direct_choices(widget)
        if not choices:
            return False
        matches = [choice for choice in choices if matches_label(choice, norm(label).casefold())]
        if len(matches) != 1 or not self._enabled(matches[0]):
            raise ToolError(f"Expected one enabled {label!r} choice for {field!r}.", self.o.diagnose())
        if "active" not in (matches[0].get_attribute("class") or "").split():
            self.o.shot(f"Choose {label} for {field}", matches)
            self.o._click_target(matches[0])
            self.o.settle()
        return True

    def options(self, field):
        """Read the choices rendered by the field's own menu."""
        return self._read_options(field, lambda labels, _: labels)

    def _read_options(self, field, consume, *, complete=False):
        widget = self._field(field)
        rendered = self.o.form._select_menu_choice(widget, field, inspect=True)
        if rendered is not None:
            return consume(rendered, [widget])
        choices = self._direct_choices(widget)
        if choices:
            labels = [norm(choice.get_attribute("aria-label") or choice.get_attribute("title") or choice.inner_text())
                      for choice in choices]
            return consume(labels, choices)
        selects = self.o.visible("select", widget, timeout=0)
        if len(selects) == 1:
            labels = selects[0].evaluate("e => [...e.options].filter(o => o.value && o.value !== '__None__').map(o => o.label)")
            return consume(labels, selects)
        inp = self._input(field)
        inp.click(timeout=3000)
        try:
            self.o.settle()
            if complete and self.o.visible(".o_m2o_dropdown_option_search_more", widget, timeout=0):
                self.o.form.open_search_more(field)
                return self.o.dialog._consume_choice_labels(consume)
            return consume(self.o.form._options(), [widget, *self.o.visible(FORM_OPTIONS, self.o.page, timeout=0)])
        finally:
            if inp.get_attribute("aria-expanded") == "true":
                inp.press("Escape", timeout=3000)

    def _direct_choices(self, widget):
        o = self.o
        toggles = o.visible(".o_colorlist_toggler", widget, timeout=0)
        if len(toggles) == 1:
            o._click_target(toggles[0])
        return o.visible(".o_selection_badge, .o_colorlist button[data-color]:not(.o_colorlist_toggler)",
                         widget, timeout=0)

    def _selected_choice(self, field):
        o = self.o
        widgets = o.visible(f".o_field_widget[name]", self._field_scope(), timeout=0)
        targets = [widget for widget in widgets if widget.get_attribute("name") == field]
        if len(targets) != 1:
            raise ToolError(f"Expected one widget for {field!r}, found {len(targets)}.", o.diagnose())
        selected = o.visible(".o_selection_badge.active, .o_colorlist button[data-color].active, .o_colorlist_toggler",
                             targets[0], timeout=0)
        if len(selected) != 1:
            raise ToolError(f"Expected one selected badge or color in {field!r}.", o.diagnose())
        return selected[0]

    def lang(self):
        """Active language code of the signed-in user (e.g. 'en_US', 'ja_JP')."""
        from .locale import current_lang
        return current_lang(self.o)

    def langs(self):
        """Active languages installed in this Odoo database."""
        from .locale import active_langs
        return active_langs(self.o.rpc)

    def set_lang(self, code, *, reload_page=True):
        """Quickly switch the current user's language (e.g. 'ja_JP') and reload the screen; auto-restored on close."""
        from .locale import set_lang
        return set_lang(self.o, code, reload_page=reload_page)

    def as_lang(self, code):
        """Context manager: temporarily switch the current user's language and restore it on exit."""
        from .locale import as_lang
        return as_lang(self.o, code)

    def restore_lang(self):
        """Restore the original language if set_lang() changed it during this run."""
        from .locale import restore_lang
        return restore_lang(self.o)
