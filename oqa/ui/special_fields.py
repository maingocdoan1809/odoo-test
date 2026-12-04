"""Operations for attachment fields and checkbox collections."""
import re

from .. import OqaError
from .errors import ToolError, norm

ATTACHMENT = ".o_attachment_many2many[title]"


class SpecialFields:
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
        self._confirm_choice(name, label)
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
