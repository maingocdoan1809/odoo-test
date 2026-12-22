"""Input controls on client actions and Odoo forms addressed by their labels."""

from .errors import ToolError, exact_text, norm

INPUT = "input:not([type=hidden], [type=file], [type=password], [type=checkbox], [type=radio]), textarea, select"
RECORD_OPTIONS = ".o-autocomplete--dropdown-item:not(.o_m2o_dropdown_option) [role=option]"


class LabeledInputs:
    def input_labels(self, *, scope="active"):
        """Discover visible label text and aria-labels for inputs in this scope."""
        root = self._root(scope)
        labels = root.locator("label:visible").all_inner_texts()
        labels += root.locator(f":is({INPUT}):visible[aria-label]").evaluate_all(
            "items => items.map(item => item.getAttribute('aria-label'))")
        return list(dict.fromkeys(norm(label) for label in labels if norm(label)))

    def _labeled_input(self, label, scope):
        o = self.o
        root = self._root(scope)
        label = norm(label)
        controls = root.locator(f":is({INPUT}):visible")
        matches = root.get_by_label(label, exact=True).and_(controls).all()
        if not matches and label:
            for caption in root.locator("label:visible").filter(has_text=exact_text(label)).all():
                sibling = caption.locator("xpath=following-sibling::*[1]")
                matches.extend(sibling.and_(controls).all())
                matches.extend(sibling.locator(f":is({INPUT}):visible").all())
        if len(matches) != 1:
            raise ToolError(f"Found {len(matches)} visible inputs labeled {label!r} in {scope}.", o.diagnose())
        return matches[0]

    def _await_label(self, label, scope):
        """A dialog shows its frame before its content has loaded: give the label a moment. The search that follows reports a missing one."""
        from playwright.sync_api import TimeoutError as BrowserTimeout

        root = self._root(scope)
        try:
            root.locator("label:visible").filter(has_text=exact_text(norm(label))).or_(root.get_by_label(norm(label), exact=True)).first.wait_for(timeout=3000)
        except BrowserTimeout:
            pass

    def label_value(self, label, *, scope="active"):
        """Read a text box or combobox identified by its visible label."""
        return self._labeled_input(label, scope).input_value(timeout=3000)

    def label_fill(self, label, value, *, scope="active"):
        """Fill a plain text input and let Odoo commit its change on blur."""
        o = self.o
        self._await_label(label, scope)
        control = self._labeled_input(label, scope)
        if not control.is_editable() or control.get_attribute("role") == "combobox" or control.evaluate("el => el.tagName") == "SELECT":
            raise ToolError(f"Input {label!r} is not an editable text box.", o.diagnose())
        o.shot(f"Fill {label}", [control])
        control.fill(str(value), timeout=3000)
        control.blur(timeout=3000)
        o.settle()

    def _label_autocomplete(self, label, scope):
        control = self._labeled_input(label, scope)
        return control, self._autocomplete_options(label, control)

    def _autocomplete_options(self, label, control):
        owner = control.locator("xpath=ancestor::*[contains(concat(' ', normalize-space(@class), ' '), ' o-autocomplete ')][1]")
        if owner.count() != 1 or not control.is_editable():
            raise ToolError(f"Input {label!r} has no editable Odoo autocomplete.", self.o.diagnose())
        return owner.locator(f"{RECORD_OPTIONS}:visible")

    def label_options(self, label, *, scope="active"):
        """Read options from this input's own Odoo autocomplete menu."""
        control, options = self._label_autocomplete(label, scope)
        if control.get_attribute("aria-expanded") != "true":
            self.o._click_target(control)
        try:
            self.o.settle()
            return [norm(text) for text in options.all_inner_texts()]
        finally:
            control.press("Escape", timeout=3000)

    def label_choose(self, label, option, *, scope="active"):
        """Select an exact displayed option: of a radio group under its label, a plain drop-down, or a record of the input's autocomplete."""
        self._await_label(label, scope)
        group = self._root(scope).locator("label:visible").filter(has_text=exact_text(norm(label))).locator("xpath=following-sibling::*[1]")
        radio = group.get_by_role("radio", name=norm(option), exact=True)
        if radio.count() == 1:
            self.o.shot(f"{label}: choose {option}", [radio])
            radio.check(timeout=3000)
            return self.o.settle()
        control = self._labeled_input(label, scope)
        if control.evaluate("el => el.tagName") != "SELECT":
            return self._choose_autocomplete(label, option, control)
        options = [norm(text) for text in control.locator("option").all_inner_texts()]
        if options.count(norm(option)) != 1:
            raise ToolError(f"Input {label!r} has no single option {option!r}. Options: {options}", self.o.diagnose())
        self.o.shot(f"{label}: choose {option}", [control])
        control.select_option(index=options.index(norm(option)))
        self.o.settle()

    def _choose_autocomplete(self, label, option, control):
        from playwright.sync_api import TimeoutError as BrowserTimeout

        o = self.o
        options = self._autocomplete_options(label, control)
        control.fill(str(option), timeout=3000)
        # A prefilled input can reopen its menu without dispatching a change event.
        if control.get_attribute("aria-expanded") != "true":
            control.press("ArrowDown", timeout=3000)
        matches = options.and_(options.page.get_by_role("option", name=norm(option), exact=True))
        try:
            matches.first.wait_for(timeout=3000)
        except BrowserTimeout:
            raise ToolError(f"Input {label!r} has no option {option!r}. "
                            f"Visible options: {options.all_inner_texts()}", o.diagnose()) from None
        if matches.count() != 1:
            raise ToolError(f"Input {label!r} has multiple options named {option!r}.", o.diagnose())
        o.shot(f"{label}: choose {option}", [control, matches])
        o._click_target(matches)
        o.settle()
