"""Operations for attachment fields and checkbox collections."""
import re

from .. import OqaError
from .date_ranges import DateRanges
from .downloads import capture_download
from .errors import ToolError, norm
from .properties import Properties
from .relations import Relations
from .smart_buttons import SmartButtons
from .visual_fields import VisualFields

ATTACHMENT = ".o_attachment_many2many[title]"


class SpecialFields(DateRanges, Relations, SmartButtons, VisualFields, Properties):
    def _form_pager(self):
        o = self.o
        pagers = o.visible(".o_form_view .o_control_panel .o_pager", o.scope(), timeout=0)
        if len(pagers) != 1:
            raise ToolError(f"Expected one active form pager, found {len(pagers)}.", o.diagnose())
        return pagers[0]

    def page_range(self, *, exact=False):
        """Read the position and total displayed by the active form pager."""
        return self.o.list._read_page(self._form_pager(), exact)

    def page(self, direction):
        """Move to the next or previous record with the form pager."""
        self.o.list._move_page(self._form_navigation_pager(), direction)

    def page_to(self, position):
        """Open a record by its position in the active form pager."""
        return self.o.list._jump_page(self._form_navigation_pager(), position)

    def _form_navigation_pager(self):
        o = self.o
        if o.visible(".o_form_dirty", o.scope(), timeout=0):
            raise ToolError("Save or discard the form before moving to another record.", o.diagnose())
        return self._form_pager()

    def _state_widgets(self, name):
        o = self.o
        root = self.row or o.scope()
        if not self.row and not o.visible(".o_form_view", root, timeout=0):
            raise ToolError("Field state requires an active form or an edited line.", o.diagnose())
        selector = ".o_field_widget[name]" if self.row else ".o_field_widget[name]:not(.o_field_x2many *)"
        widgets = o.visible(selector, root, timeout=0)
        return [widget for widget in widgets if widget.get_attribute("name") == name]

    def field_state(self, name):
        """Read Odoo's field modifiers from the active form or edited line."""
        def read():
            return [{"readonly": "o_readonly_modifier" in (widget.get_attribute("class") or "").split(),
                     "required": "o_required_modifier" in (widget.get_attribute("class") or "").split()}
                    for widget in self._state_widgets(name)]

        states = read()
        if not states and self.row is None and self.o.notebook.reveal(name):     # Odoo renders only the active tab
            states = read()
        return {"visible": bool(states), "widgets": states}

    def _statusbar(self, name):
        o = self.o
        widget = self.widget(name, for_read=True)
        bars = o.visible(".o_statusbar_status[role=radiogroup]", widget, timeout=0)
        if len(bars) != 1:
            raise ToolError(f"Field {name!r} has no unique visible status bar.", o.diagnose())
        return bars[0]

    def status_steps(self, name):
        """Read visible status labels, including the current and disabled steps."""
        bar = self._statusbar(name)
        steps = bar.locator('button[role="radio"]:visible').evaluate_all("""nodes => nodes.map(button => ({
            label: button.innerText.trim(), current: button.getAttribute('aria-current') === 'step',
            enabled: !button.disabled
        }))""")
        if not steps:
            return [{"label": norm(self._status_current(name).inner_text()), "current": True, "enabled": False}]
        return steps

    def _status_current(self, name):
        o = self.o
        bar = self._statusbar(name)
        current = o.visible('button[role="radio"][aria-current=step]', bar, timeout=0)
        if not current:
            current = o.visible("button.dropdown-toggle:not([aria-label])", bar, timeout=0)
        if len(current) != 1:
            raise ToolError(f"Status bar {name!r} has no unique visible current step.", o.diagnose())
        return current[0]

    def status_choose(self, name, label):
        """Click an enabled native status step. Odoo may save this change immediately."""
        o = self.o
        bar = self._statusbar(name)
        wanted = norm(label)
        direct = [button for button in o.visible('button[role="radio"]', bar, timeout=0)
                  if norm(button.inner_text()) == wanted]
        if len(direct) == 1 and direct[0].get_attribute("aria-current") == "step":
            return
        if not direct:
            if norm(self._status_current(name).inner_text()) == wanted:
                return
            for toggle in o.visible("button.dropdown-toggle:enabled", bar, timeout=0):
                if toggle.get_attribute("aria-expanded") != "true":
                    o._click_target(toggle)
                menus = o.visible(".o-dropdown--menu", o.page)
                if len(menus) != 1:
                    raise ToolError("Expected one open status bar menu.", o.diagnose())
                direct = [item for item in o.visible(".dropdown-item", menus[0], timeout=0)
                          if norm(item.inner_text()) == wanted]
                if direct:
                    break
                o._click_target(toggle)
        if len(direct) != 1 or not direct[0].is_enabled() or direct[0].get_attribute("aria-disabled") == "true":
            raise ToolError(f"Expected one enabled status step {label!r} for {name!r}.", o.diagnose())
        o.shot(f"Choose status {label} for {name}", direct)
        o._click_target(direct[0])
        o.settle()

    def open_search_more(self, name):
        """Open the standard record selector from a relation autocomplete."""
        o = self.o
        widgets = self._state_widgets(name)
        if len(widgets) != 1:
            raise ToolError(f"Expected one visible widget for {name!r}, found {len(widgets)}.", o.diagnose())
        inputs = o.visible(".o-autocomplete input[role=combobox]", widgets[0], timeout=0)
        if len(inputs) != 1 or not inputs[0].is_editable():
            raise ToolError(f"{name!r} has no unique editable autocomplete.", o.diagnose())
        if inputs[0].get_attribute("aria-expanded") != "true":
            o._click_target(inputs[0])
        options = o.visible(".o_m2o_dropdown_option_search_more [role=option], "
                            ".o_m2o_dropdown_option_search_more a", widgets[0])
        if len(options) != 1:
            raise ToolError(f"{name!r} offers no unique Search more option.", o.diagnose())
        o.shot(f"Search more for {name}", options)
        o._click_target(options[0])
        o.dialog._record_list()

    def _editable_relation_widget(self, name):
        o = self.o
        items = [widget for widget in self._state_widgets(name)
                 if "o_readonly_modifier" not in (widget.get_attribute("class") or "").split()]
        if len(items) != 1:
            raise ToolError(f"Expected one editable widget for {name!r}, found {len(items)}.", o.diagnose())
        return items[0]

    def clear_relation(self, name):
        """Clear an editable many2one using the widget's empty value."""
        o = self.o
        widget = self._editable_relation_widget(name)
        if "o_field_many2one" not in (widget.get_attribute("class") or "").split() and self._type(name) != "many2one":
            raise ToolError(f"{name!r} is not a many2one field.", o.diagnose())
        if not norm(self.read(name, widget)):
            return
        selects = o.visible("select", widget, timeout=0)
        inputs = o.visible(".o-autocomplete input[role=combobox]", widget, timeout=0)
        empty_text = ""
        o.shot(f"Clear relation {name}", [widget])
        if len(selects) == 1:
            choices = selects[0].locator("option").evaluate_all("nodes => nodes.map(node => node.value)")
            empty = [value for value in choices if value in {"", "false", "__None__"}]
            if len(empty) != 1:
                raise ToolError(f"{name!r} has no unique empty choice.", o.diagnose())
            selects[0].select_option(value=empty[0], timeout=3000)
        elif len(inputs) == 1 and inputs[0].is_editable():
            inputs[0].fill("", timeout=3000)
            inputs[0].blur(timeout=3000)
        elif len(o.visible(".o_select_menu_toggler, .o_select_menu_input", widget, timeout=0)) == 1:
            # Odoo 19 select menu: no <select>, the empty value is the "--None--" item at the top of the dropdown.
            o._click_target(o.visible(".o_select_menu_toggler, .o_select_menu_input", widget, timeout=0)[0])
            items = o.visible(".o_select_menu_menu .o-dropdown-item", o.page, timeout=2)
            blanks = [i for i in items if re.fullmatch(r"\s*|[-–—ー]{1,3}[^-–—ー]{0,12}[-–—ー]{1,3}", norm(i.inner_text()))]
            if len(blanks) != 1:
                raise ToolError(f"{name!r} select menu has {len(blanks)} empty choices; a required selection cannot be cleared.", o.diagnose())
            empty_text = norm(blanks[0].inner_text())
            o._click_target(blanks[0])
        else:
            raise ToolError(f"{name!r} has no unique editable relation control.", o.diagnose())
        o.settle()
        if norm(self.read(name, self._editable_relation_widget(name))) not in ("", empty_text):
            raise ToolError(f"{name!r} stayed populated after clearing.", o.diagnose())

    def remove_tag(self, name, label):
        """Remove one uniquely labeled tag using its own remove control."""
        o = self.o
        widget = self._editable_relation_widget(name)
        tags = [tag for tag in o.visible(".o_tag:has(.o_delete), .badge:has(.o_delete)", widget, timeout=0)
                if norm(tag.inner_text()) == norm(label)]
        if len(tags) != 1:
            raise ToolError(f"{name!r} has {len(tags)} removable tags labeled {label!r}.", o.diagnose())
        button = tags[0].locator(".o_delete:visible")
        if button.count() != 1:
            raise ToolError(f"Tag {label!r} has no unique remove control.", o.diagnose())
        o.shot(f"Remove {label} from {name}", tags)
        o._click_target(button)
        o.settle()

    def _select_menu_choice(self, widget, name, value=None, *, inspect=False):
        """Use the SelectMenu owned by this Odoo field, including a lazily loaded many2one."""
        o = self.o
        owner = widget.locator(".o_select_menu[data-id]:visible")
        if owner.count() != 1:
            return None
        menu_id = owner.get_attribute("data-id")
        if not menu_id or not menu_id.isdecimal():
            return None
        toggle = owner.locator(".o_select_menu_toggler:visible")
        if toggle.get_attribute("aria-expanded") != "true":
            o._click_target(toggle)
        selector = f'.o_select_menu_menu:has(.o_select_menu_searchbox[data-id="{menu_id}"]) .o_select_menu_item'
        options = [(norm(option.inner_text()), option) for option in o.visible(selector, o.page)]
        if inspect:
            o.page.keyboard.press("Escape")
            return [label for label, _ in options if label and label != "__None__"]
        wanted = self._selection_label(name, value) if value is not None else None
        matches = [(label, option) for label, option in options
                   if label not in ("", "__None__") and (wanted is None or label.casefold() == wanted.casefold())]
        if not matches and wanted is not None and toggle.evaluate("el => el.tagName === 'INPUT'"):
            from playwright.sync_api import TimeoutError as BrowserTimeout

            toggle.fill(wanted)
            pattern = r"^\s*" + r"\s+".join(re.escape(word) for word in wanted.split()) + r"\s*$"
            filtered = o.page.locator(f"{selector}:visible").filter(has_text=re.compile(pattern, re.I))
            try:
                filtered.first.wait_for(state="visible", timeout=2500)
                matches = [(norm(option.inner_text()), option) for option in filtered.all()]
            except BrowserTimeout:
                pass
        if not matches or (value is not None and len(matches) != 1):
            o.page.keyboard.press("Escape")
            shown = [label for label, _ in options if label not in ("", "__None__")][:12]
            raise ToolError(f"{name}: found {len(matches)} SelectMenu choices for {value!r}. Visible choices: {shown}.", o.diagnose())
        label, option = matches[0]
        o._click_target(option)
        self._confirm_choice(name, label, widget)
        return label

    def _selection_label(self, name, value):
        o = self.o
        if o.model:
            try:
                pairs = o.rpc.fields(o.model).get(name, {}).get("selection") or []
                return norm(dict(pairs).get(value, value))
            except OqaError:
                pass
        return norm(value)

    def upload(self, name, file_path):
        """Upload one file or a sequence of files to a binary, image, or attachment field."""
        o = self.o
        widget = self.widget(name)
        inputs = widget.locator("input[type=file]")
        if inputs.count() != 1:
            raise ToolError(f"Field {name!r} has no unique file input.", o.diagnose())
        files = [str(path) for path in file_path] if isinstance(file_path, (list, tuple)) else str(file_path)
        inputs.set_input_files(files, timeout=3000)
        o.settle()

    def _attachments(self, name, *, editable=False):
        widget = self.widget(name, for_read=not editable)
        classes = (widget.get_attribute("class") or "").split()
        if "o_field_many2many_binary" not in classes:
            raise ToolError(f"Field {name!r} does not render Odoo's attachment widget.", self.o.diagnose())
        return widget, [(item.get_attribute("title"), item) for item in self.o.visible(ATTACHMENT, widget, timeout=0)]

    def download(self, name):
        """Download a binary field using its own visible button."""
        o = self.o
        widgets = self._state_widgets(name)
        if len(widgets) != 1:
            raise ToolError(f"Field {name!r} has {len(widgets)} visible widgets.", o.diagnose())
        buttons = o.visible(".o_download_file_button", widgets[0], timeout=0)
        if len(buttons) != 1 or not buttons[0].is_enabled():
            raise ToolError(f"Field {name!r} has no unique enabled binary download button.", o.diagnose())
        return capture_download(o, buttons[0], f"Download field {name}")

    def attachment_names(self, name):
        """Read the names shown in an attachment field."""
        _, attachments = self._attachments(name)
        return [filename for filename, _ in attachments]

    def remove_attachment(self, name, filename):
        """Remove the uniquely named attachment in this field."""
        o = self.o
        _, attachments = self._attachments(name, editable=True)
        matches = [attachment for title, attachment in attachments if filename == title]
        if len(matches) != 1:
            raise ToolError(f"Field {name!r} has {len(matches)} attachments named {filename!r}.", o.diagnose())
        controls = o.visible(".o_attachment_delete", matches[0], timeout=0)
        if len(controls) != 1:
            raise ToolError(f"Attachment {filename!r} has no unique Remove control.", o.diagnose())
        o.shot(f"Remove attachment {filename}", matches)
        o._click_target(controls[0])
        o.settle()

    def check_options(self, name, *labels, checked=True):
        """Set choices in a many2many checkbox widget by their exact visible labels."""
        o = self.o
        widget = self.widget(name)
        for label in labels:
            matches = [box for box in widget.get_by_role("checkbox", name=norm(label), exact=True).all()
                       if box.is_visible()]
            if len(matches) != 1:
                raise ToolError(f"Field {name!r} has {len(matches)} visible checkboxes labeled {label!r}.", o.diagnose())
            o.shot(f"{'Check' if checked else 'Uncheck'} {label}", matches)
            matches[0].set_checked(checked, timeout=3000)
            o.settle()
