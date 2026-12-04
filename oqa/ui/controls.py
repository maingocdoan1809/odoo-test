"""Small, semantic browser operations for composing a path through an Odoo view."""
import re

from .errors import ToolError, norm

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


class Controls:
    def __init__(self, o):
        self.o = o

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

    def _target(self, label, scope, role):
        o = self.o
        if role not in _CLICKABLE:
            raise ToolError(f"Unsupported control role {role!r}.")
        want = norm(label).casefold()
        candidates = o.visible(_CLICKABLE[role], self._root(scope), timeout=0)
        matches = [item for item in candidates if matches_label(item, want)
                   and item.is_enabled() and item.get_attribute("aria-disabled") != "true"]
        if len(matches) != 1:
            hint = " Try dialog_header, dialog_body or dialog_footer to disambiguate." if len(matches) > 1 and scope == "dialog" else ""
            raise ToolError(f"Found {len(matches)} enabled {role} controls named {label!r} in {scope}.{hint}", o.diagnose())
        return matches[0]

    def click(self, label, *, scope="active", role="button"):
        """Click one enabled control by exact visible label, title, or aria-label."""
        target = self._target(label, scope, role)
        self.o.shot(f"Click {label} ({scope})", [target])
        self.o._click_target(target)
        self.o.settle()

    def inspect(self, label, *, scope="active", role="button"):
        """Locate an enabled control and report whether it opens a menu."""
        target = self._target(label, scope, role)
        return {"label": label, "scope": scope, "role": role,
                "expanded": target.get_attribute("aria-expanded")}

    def _field(self, field):
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", field):
            raise ToolError(f"Invalid technical field name {field!r}.")
        o = self.o
        found = o.visible(f".o_field_widget[name='{field}']:not(.o_readonly_modifier)", o.scope(), timeout=0)
        if len(found) != 1:
            raise ToolError(f"Found {len(found)} editable widgets for {field!r} in the active view.", o.diagnose())
        return found[0]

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
        if widget.locator("select:visible").count() == 1:
            form._select(widget, field, label)
        else:
            self._input(field)
            form._pick(widget, field, label, exact_only=True)
        self.o.settle()

    def options(self, field):
        """Read the choices rendered by the field's own menu."""
        widget = self._field(field)
        rendered = self.o.form._select_menu_choice(widget, field, inspect=True)
        if rendered is not None:
            return rendered
        selects = self.o.visible("select", widget, timeout=0)
        if len(selects) == 1:
            return selects[0].evaluate("e => [...e.options].filter(o => o.value && o.value !== '__None__').map(o => o.label)")
        inp = self._input(field)
        inp.click(timeout=3000)
        try:
            self.o.settle()
            return self.o.form._options()
        finally:
            inp.press("Escape", timeout=3000)
