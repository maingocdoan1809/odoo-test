"""Read and open the smart buttons in a standard Odoo form."""
from contextlib import contextmanager

from .errors import ScriptError, ToolError, norm

BOX = ".o-form-buttonbox:not(.o-dropdown--menu, .o_field_x2many *)"
BUTTONS = "button.oe_stat_button, a.oe_stat_button, [role=button].oe_stat_button"
MORE = ".o-dropdown--menu.o-form-buttonbox"


class SmartButtons:
    @contextmanager
    def _smart_items(self):
        o = self.o
        boxes = o.visible(BOX, o.scope(), timeout=1)
        if len(boxes) > 1:
            raise ToolError("The active form has multiple smart-button boxes.", o.diagnose())
        if not boxes:
            yield []
            return
        box = boxes[0]
        buttons = o.visible(BUTTONS, box, timeout=0)
        toggles = o.visible(".o_button_more", box, timeout=0)
        if not toggles:
            yield buttons
            return
        if len(toggles) != 1:
            raise ToolError("The form has multiple smart-button overflow controls.", o.diagnose())
        toggle = toggles[0]
        url = o.page.url
        opened = toggle.get_attribute("aria-expanded") != "true"
        try:
            if opened:
                o._click_target(toggle)
            menus = o.visible(MORE, o.page)
            if len(menus) != 1:
                raise ToolError("Expected the active form's unique smart-button menu.", o.diagnose())
            yield [*buttons, *o.visible(BUTTONS, menus[0], timeout=0)]
        finally:
            if opened and o.page.url == url and toggle.count() and toggle.get_attribute("aria-expanded") == "true":
                o._click_target(toggle)

    def _smart_info(self, button):
        counters = button.locator(".o_field_widget.o_field_statinfo[name]:visible")
        return {
            "label": norm(" ".join(button.locator(".o_stat_text:visible").all_inner_texts()))
            or norm(button.get_attribute("aria-label") or button.get_attribute("title") or button.inner_text()),
            "field": counters.first.get_attribute("name") if counters.count() == 1 else None,
            "value": norm(" ".join(button.locator(".o_stat_value:visible").all_inner_texts())),
            "enabled": button.is_enabled() and button.get_attribute("aria-disabled") != "true",
        }

    def _smart_matches(self, buttons, label, field):
        if bool(label) == bool(field):
            raise ToolError("Specify one visible smart-button label or technical counter field.")
        key, reference = ("field", field) if field else ("label", label)
        return [(item, info) for item in buttons if norm((info := self._smart_info(item))[key]) == norm(reference)]

    def smart_buttons(self):
        """Read visible labels and counters, including buttons in the More menu."""
        with self._smart_items() as buttons:
            return [self._smart_info(button) for button in buttons]

    def _smart_target(self, info):
        """Model a counter like invoice_count opens, read from its sibling invoice_ids; None when unknown."""
        field = info.get("field") or ""
        if not field.endswith("_count"):
            return None
        try:
            fields = self.o.rpc.fields(self.o.model)
        except Exception:
            return None
        base = field[:-len("_count")]
        for name in (base + "_ids", base + "s_ids", base.rstrip("s") + "_ids", base + "_id"):
            if fields.get(name, {}).get("relation"):
                return fields[name]["relation"]
        return None

    def smart_open(self, label=None, *, field=None, to=None):
        """Click one enabled smart button by its own label or counter field.
        to="account.move" checks the button opened that model; alone, it picks the button whose counter targets it."""
        o = self.o
        with self._smart_items() as buttons:
            if to and not label and not field:
                infos = [(button, self._smart_info(button)) for button in buttons]
                matches = [(button, info) for button, info in infos if self._smart_target(info) == to]
                if len(matches) != 1:
                    shown = ", ".join(f"{i['label']!r} ({i['field']})" for _, i in infos)
                    raise ToolError(f"No unique smart button is known to open {to}. Name it by label or field. "
                                    f"Smart buttons: {shown or 'none'}.", o.diagnose())
            else:
                matches = self._smart_matches(buttons, label, field)
            if len(matches) != 1 or not matches[0][1]["enabled"]:
                raise ToolError(f"Expected one enabled smart button for {field or label or to!r}.", o.diagnose())
            button, info = matches[0]
            source = o.model
            o.shot(f"Open smart button {info['label']}", [button])
            o._click_target(button)
            o.settle()
            o._sync_model()
        landed = o.where().get("model")
        if to and landed and landed != to:
            raise ScriptError(f"Smart button {info['label']!r} on {source} opened {landed}, not {to}. "
                              "Choose the smart button of the intended record.", o.diagnose())
