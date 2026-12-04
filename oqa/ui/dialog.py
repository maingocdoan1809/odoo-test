"""Controls scoped to the top Odoo dialog."""
from .controls import DIALOG_SECTIONS, matches_label
from .errors import ToolError, norm

MODAL = ".modal:not(.o_inactive_modal) .modal-content"


class Dialog:
    def __init__(self, o):
        self.o = o

    def _root(self):
        dialogs = self.o.visible(MODAL, self.o.page)
        if not dialogs:
            raise ToolError("No active dialog is visible.", self.o.diagnose())
        return dialogs[-1]

    def text(self):
        """Read the text of the active dialog."""
        return norm(self._root().inner_text())

    def confirm(self, accepted=True):
        """Accept or decline a confirmation dialog using its footer controls."""
        self.o._answer_dialog(accepted)

    def click(self, label, *, section=None):
        """Click by exact label in the active dialog, optionally within header, body, or footer."""
        o = self.o
        selector = "button"
        if section is not None:
            if section not in DIALOG_SECTIONS:
                raise ToolError(f"Unknown dialog section {section!r}.", o.diagnose())
            selector = f"{DIALOG_SECTIONS[section]} button"
        buttons = [button for button in o.visible(selector, self._root())
                   if matches_label(button, norm(label).casefold()) and button.is_enabled()
                   and button.get_attribute("aria-disabled") != "true"]
        if len(buttons) != 1:
            hint = " Specify section='header', 'body' or 'footer'." if len(buttons) > 1 and section is None else ""
            raise ToolError(f"No unique enabled button {label!r} in the active dialog.{hint}", o.diagnose())
        o.shot(f"Dialog: {label}", buttons)
        o._click_target(buttons[0])
        o.settle()
