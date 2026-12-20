"""Use the native controls of a form's many2one relation."""
from .errors import ToolError, norm
from .lines import CARD_FORM


class Relations:
    def create_related(self, field, text, *, quick=False, **values):
        """Create a record through the relation widget and select it on the parent form."""
        o = self.o
        if self._type(field) != "many2one" or not norm(text):
            raise ToolError("Provide a many2one field and a nonempty name for its new record.", o.diagnose())
        if quick and values:
            raise ToolError("Quick create only accepts a record name. Use Create and Edit to set other fields.")
        widget = self._editable_relation_widget(field)
        inputs = o.visible(".o-autocomplete input[role=combobox]", widget, timeout=0)
        if len(inputs) != 1 or not inputs[0].is_editable():
            raise ToolError(f"{field!r} has no unique editable relation autocomplete.", o.diagnose())
        parent = widget.element_handle()
        inputs[0].fill(str(text), timeout=3000)
        option = "create" if quick else "create_edit"
        items = o.visible(f".o_m2o_dropdown_option_{option} [role=option], .o_m2o_dropdown_option_{option} a", widget)
        if quick:
            items = [item for item in items if norm(text).casefold() in norm(item.inner_text()).casefold()]
        if len(items) != 1:
            raise ToolError(f"No unique {'Create' if quick else 'Create and Edit'} option in {field!r}.", o.diagnose())
        o.shot(f"Create related record in {field}", items)
        o._click_target(items[0])
        if quick:
            items[0].wait_for(state="hidden", timeout=3000)
        else:
            forms = [form for form in o.visible(CARD_FORM, o.page, timeout=3)
                     if not form.evaluate("(form, widget) => form.contains(widget)", parent)]
            if len(forms) != 1:
                raise ToolError(f"{field!r} did not open a unique related-record form.", o.diagnose())
            self.lines._edit_dialog(field, forms[0], self.lines._relation(field), values)
        o.settle()
        actual = self.value(field)
        if not actual or (quick and norm(actual) != norm(text)):
            raise ToolError(f"The new record was not selected in {field!r}.", o.diagnose())
        return actual

    def open_related(self, field):
        """Open the linked record using its displayed link or internal-link button."""
        from playwright.sync_api import TimeoutError as BrowserTimeout

        o = self.o
        if self._type(field) != "many2one":
            raise ToolError(f"{field!r} is not a many2one field.", o.diagnose())
        model = self.lines._relation(field)
        widget = self.widget(field, for_read=True)
        selector = ".o_many2one a.o_form_uri, .o_many2one button.o_external_button"
        o.shot(f"Open linked record from {field}", [widget])
        links = o.visible(selector, widget, timeout=0)
        if not links:
            selections = o.visible(".o_field_many2one_selection", widget, timeout=0)
            if len(selections) == 1:
                selections[0].hover(timeout=3000)
                links = o.visible(selector, widget, timeout=0)
        if len(links) != 1 or not links[0].is_enabled():
            raise ToolError(f"{field!r} offers no unique enabled linked-record control.", o.diagnose())
        target = widget.element_handle()
        url = o.page.url
        o._click_target(links[0])
        try:
            o.page.wait_for_function(
                """([url, widget, dialog]) => location.href !== url ||
                    [...document.querySelectorAll(dialog)].some(form =>
                        form.getClientRects().length && !form.contains(widget))""",
                arg=[url, target, CARD_FORM], timeout=5000,
            )
        except BrowserTimeout:
            raise ToolError(f"The link in {field!r} did not open a related record.", o.diagnose()) from None
        o._wait_view(".o_form_view")
        if o.page.url != url and o.model != model:
            o.model, o.action_xmlid = model, None
