"""Custom rules entered through the Odoo search panel."""
import json
import re
import time
from contextlib import contextmanager, suppress
from datetime import date, datetime

from . import vocab
from .elements import only_visible
from .errors import ToolError, exact_text, norm
from .js import MODAL

RULE = ".o_tree_editor_condition"
FIELD = ".o_model_field_selector_popover_item"
EDITOR = ".o_tree_editor_editor"
CODE_EDITOR = ".o_domain_selector_debug_container textarea"
FAVORITES = ".o_favorite_menu"
SECTIONS = {"filter": ".o_filter_menu", "group": ".o_group_by_menu", "favorite": FAVORITES}
SEARCH_MENU = ".o_searchview_dropdown_toggler, .o_control_panel .o_dropdown_toggler_btn"
MENU_ITEMS = ":scope > :is(.o_menu_item, .dropdown-item), :scope > .o_accordion > .o_accordion_toggle"
SUBOPTIONS = ".o_accordion_values [role=menuitemcheckbox]"
PANEL_SECTIONS = ".o_search_panel section.o_search_panel_section"
PANEL_VALUES = ".o_search_panel_category_value > header, .o_search_panel_filter_value > .form-check"


class SearchRules:
    def _open_search_menu(self):
        o = self.o
        toggle = only_visible(o, SEARCH_MENU, o.page, "control panel search menu")
        if toggle.get_attribute("aria-expanded") != "true":
            o._click_target(toggle)
        return toggle

    @contextmanager
    def _search_section(self, kind):
        if kind not in SECTIONS:
            raise ToolError(f"Unsupported search section {kind!r}.")
        self._ensure_list()
        o = self.o
        toggle = self._open_search_menu()
        try:
            yield only_visible(o, SECTIONS[kind], o.page, f"{kind} section")
        finally:
            if toggle.count() and toggle.get_attribute("aria-expanded") == "true":
                try:
                    o._click_target(toggle)
                except Exception:
                    # A dialog Odoo raised over the menu (the record is gone, say) stays for the check that follows.
                    if not o.visible(MODAL, o.page, timeout=0):
                        raise

    def _named_search_item(self, items, label, description):
        matches = [item for item in items if norm(item.inner_text()) == norm(label)]
        if len(matches) != 1:
            raise ToolError(f"Found {len(matches)} {description} named {label!r}. "
                            f"Available: {[norm(item.inner_text()) for item in items][:20]}", self.o.diagnose())
        return matches[0]

    def _accordion_options(self, item, label):
        o = self.o
        state = item.get_attribute("aria-expanded")
        if state not in {"true", "false"}:
            raise ToolError(f"{label!r} has no menu options.", o.diagnose())
        if state == "false":
            o._click_target(item)
        return o.visible(SUBOPTIONS, item.locator("xpath=.."), timeout=1)

    def search_menu_items(self, kind, *, parent=None):
        """Discover available filter or group labels and their selected state."""
        if kind not in {"filter", "group"}:
            raise ToolError("Search menu discovery expects filter or group.")
        with self._search_section(kind) as section:
            items = self.o.visible(MENU_ITEMS, section, timeout=0)
            if parent is not None:
                items = self._accordion_options(self._named_search_item(items, parent, "search items"), parent)
            return [{"label": norm(item.inner_text()),
                     "selected": item.get_attribute("aria-checked") == "true"
                     or "selected" in (item.get_attribute("class") or "").split(),
                     "has_options": item.get_attribute("aria-expanded") in {"true", "false"}} for item in items]

    def _menu_item(self, label, kind, enabled, option=None):
        o = self.o
        with self._search_section(kind) as section:
            item = self._named_search_item(o.visible(MENU_ITEMS, section, timeout=0), label, f"{kind} items")
            if option is not None:
                item = self._named_search_item(self._accordion_options(item, label), option, f"{label!r} options")
            elif item.get_attribute("aria-expanded") in {"true", "false"}:
                raise ToolError(f"{kind} {label!r} requires a visible option.", o.diagnose())
            self._set_search_item(item, enabled, f"{kind} {label}" + (f" / {option}" if option is not None else ""))

    def _set_search_item(self, item, enabled, description):
        o = self.o
        state = item.get_attribute("aria-checked")
        if enabled is not None and state not in {"true", "false"}:
            raise ToolError(f"{description} has no checked state.", o.diagnose())
        if enabled is None or (state == "true") != enabled:
            from .search_stability import fingerprint, wait

            before = fingerprint(o)
            o.shot(description, [item])
            o._click_target(item)
            wait(o, before)

    def filter(self, label, *, enabled=None, option=None):
        """Toggle a ready filter or an option in its submenu."""
        self._menu_item(label, "filter", enabled, option)

    def group(self, label, *, enabled=None, option=None):
        """Toggle a ready group or one of its date intervals."""
        self._menu_item(label, "group", enabled, option)

    def _facet_items(self, value):
        self._ensure_list()
        o = self.o
        return [facet for facet in o.visible(".o_searchview_facet", o.scope(), timeout=0)
                if norm(value) in [norm(text) for text in facet.locator(".o_facet_value:visible").all_inner_texts()]]

    def remove_facet(self, value):
        """Remove only the search facet containing the exact displayed value."""
        o = self.o
        facets = self._facet_items(value)
        if len(facets) != 1:
            raise ToolError(f"Found {len(facets)} search facets containing {value!r}.", o.diagnose())
        button = only_visible(o, ".o_facet_remove", facets[0], "facet Remove control")
        o.shot(f"Remove search facet {value}", [facets[0]])
        o._click_target(button)
        o.settle()

    def _expand_related_search(self, field, query, label):
        o = self.o
        label = norm(label or self._label(field))
        if not norm(query):
            raise ToolError("A related-record search needs query text.")
        self._ensure_list()
        box = only_visible(o, ".o_searchview_input", o.scope(), "active search input")
        box.fill(str(query), timeout=3000)
        menu = only_visible(o, ".o_searchview_autocomplete", o.page, "quick search suggestions")
        parents = o.visible(".o-dropdown-item:not(.o_indent):has(> .o_expand)", menu, timeout=0)
        matches = [item for item in parents if norm(item.locator("a:not(.o_expand) > b").first.inner_text()) == label]
        if len(matches) != 1:
            raise ToolError(f"Found {len(matches)} expandable search suggestions for {label!r}.", o.diagnose())
        parent = matches[0]
        indent = "contains(concat(' ', normalize-space(@class), ' '), ' o_indent ')"
        position = parent.locator(f"xpath=preceding-sibling::*[not({indent})]").count() + 1
        siblings = parent.locator(
            f"xpath=following-sibling::*[{indent}][count(preceding-sibling::*[not({indent})])={position}]"
        )
        expand = only_visible(o, ".o_expand", parent, "search suggestion Expand control")
        if expand.locator(".fa-caret-right").count():
            o._click_target(expand)
        return siblings, label

    def search_related(self, field, query, record, *, label=None):
        """Apply an exact related-record suggestion instead of a text lookup."""
        from playwright.sync_api import TimeoutError as BrowserTimeout

        o = self.o
        record = norm(record)
        if not record:
            raise ToolError("A related-record search needs an exact displayed record name.")
        siblings, label = self._expand_related_search(field, query, label)
        pattern = exact_text(record)
        options = siblings.filter(has_text=pattern)
        for _ in range(6):
            try:
                options.first.wait_for(timeout=1000)
            except BrowserTimeout:
                more = siblings.locator(".text-action:visible")
                if more.count() != 1:
                    break
                o._click_target(more)
                o.settle()
                continue
            if options.count() != 1:
                raise ToolError(f"More than one suggestion in {label!r} is named {record!r}.", o.diagnose())
            o.shot(f"Search {label} for record {record}", [options])
            o._click_target(options)
            o.settle()
            return
        raise ToolError(f"No related suggestion {record!r} appeared for {label!r}.", o.diagnose())

    def _panel_sections(self):
        o = self.o
        sections = o.visible(PANEL_SECTIONS, o.scope(), timeout=0)
        if not sections:
            sidebar = o.visible(".o_search_panel_sidebar button", o.scope(), timeout=0)
            if len(sidebar) == 1:
                o._click_target(sidebar[0])
            sections = o.visible(PANEL_SECTIONS, o.scope(), timeout=2)
        return sections

    def _panel_title(self, section):
        return norm(section.locator(".o_search_panel_section_header b").text_content())

    def _panel_option(self, section, label):
        o = self.o
        panels = self._panel_sections()
        sections = [item for item in panels if self._panel_title(item).casefold() == norm(section).casefold()]
        if len(sections) != 1:
            titles = [self._panel_title(item) for item in panels]
            raise ToolError(f"Expected one search panel section {section!r}. Visible sections: {titles}.", o.diagnose())
        options = [item for item in o.visible(PANEL_VALUES, sections[0], timeout=0)
                   if norm(item.locator(".o_search_panel_label_title").inner_text()) == norm(label)]
        if len(options) != 1:
            raise ToolError(f"Found {len(options)} search panel choices named {label!r} in {section!r}.", o.diagnose())
        return options[0]

    def panel_options(self):
        """Read the current sidebar's section labels and visible choices."""
        return {self._panel_title(section): [norm(label) for label in section.locator(
            ".o_search_panel_category_value > header .o_search_panel_label_title:visible, "
            ".o_search_panel_filter_value .o_search_panel_label_title:visible").all_inner_texts()]
                for section in self._panel_sections()}

    def _panel_active(self, option):
        checkbox = option.locator("input[type=checkbox]")
        return checkbox.is_checked() if checkbox.count() else "active" in (option.get_attribute("class") or "").split()

    def panel_select(self, section, label, *, enabled=True):
        """Choose a sidebar category or check/uncheck a sidebar filter."""
        o = self.o
        option = self._panel_option(section, label)
        checkbox = option.locator("input[type=checkbox]")
        if not checkbox.count() and not enabled:
            raise ToolError("To reset a sidebar category, select its All option.", o.diagnose())
        if self._panel_active(option) != enabled:
            target = option.locator("label") if checkbox.count() else option.locator(".o_search_panel_label_title")
            o.shot(f"Search panel {section} / {label}", [option])
            o._click_target(target)
            o.settle()

    def panel_expand(self, section, label, *, expanded=True):
        """Expand or fold the child choices of a sidebar category."""
        o = self.o
        option = self._panel_option(section, label)
        toggle = only_visible(o, "button.o_toggle_fold:has(i)", option, "category expand control", timeout=0)
        if bool(toggle.locator(".fa-caret-down").count()) != expanded:
            o.shot(f"{'Expand' if expanded else 'Fold'} search panel {section} / {label}", [option])
            o._click_target(toggle)
            o.settle()

    def group_by(self, field):
        """Select a technical field in the search panel's Custom Group picker."""
        o = self.o
        self._ensure_list()
        toggle = self._open_search_menu()
        try:
            picker = only_visible(o, "select.o_add_custom_group_menu", o.page, "custom group picker")
            options = picker.locator("option:not([disabled])").evaluate_all("items => items.map(item => item.value)")
            if field not in options:
                raise ToolError(f"Custom grouping is unavailable for {field!r}. Available: {options}", o.diagnose())
            picker.select_option(value=field, timeout=3000)
            o.settle()
        finally:
            if toggle.get_attribute("aria-expanded") == "true":
                o._click_target(toggle)

    def group_fields(self):
        """Labels offered by the Custom Group picker."""
        o = self.o
        self._ensure_list()
        toggle = self._open_search_menu()
        try:
            picker = only_visible(o, "select.o_add_custom_group_menu", o.page, "custom group picker")
            return [norm(text) for text in picker.locator("option:not([disabled])").all_text_contents()]
        finally:
            if toggle.get_attribute("aria-expanded") == "true":
                o._click_target(toggle)

    def filter_fields(self):
        """Labels offered by the field picker of a custom filter rule. Opens the dialog, reads them and closes it again."""
        o = self.o
        self._ensure_list()
        self._open_search_menu()
        o._click_target(only_visible(o, ".o_add_custom_filter", o.page, "Custom Filter item"))
        dialog = only_visible(o, f"{MODAL}:has({RULE})", o.page, "custom filter dialog", timeout=3)
        o._click_target(only_visible(o, f"{RULE} .o_model_field_selector_value", dialog, "field selector"))
        o.settle()
        items = o.visible(f"{FIELD} .o_model_field_selector_popover_item_name", o.page)
        labels = [norm(item.inner_text()) for item in items]
        o.shot("Fields offered by the custom filter", items[:1])
        o.page.keyboard.press("Escape")
        o.settle()
        o._click_target(only_visible(o, ".modal-header .btn-close", dialog, "close the dialog"))
        o.settle()
        return labels

    def where(self, field, operator, value):
        """Apply a single custom search rule with a text or numeric input."""
        self.where_rules([(field, operator, value)])

    def where_rules(self, rules, *, match="all"):
        """Apply flat custom rules using the visible connector label, such as all or any."""
        rules = list(rules)
        if not rules:
            raise ToolError("A custom filter requires at least one rule.")
        for field, _, _ in rules:
            if not re.fullmatch(r"[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*", field):
                raise ToolError(f"Invalid technical field name {field!r}.")
        o = self.o
        dialog = self._custom_filter_dialog()
        rule = only_visible(o, RULE, dialog, "custom filter rule")
        self._edit_rule(rule, *rules[0])
        if len(rules) > 1:
            connector = only_visible(o, ".o_tree_editor_connector_value button", dialog, "rule connector")
            if norm(connector.inner_text()).casefold() != norm(match).casefold():
                o._click_target(connector)
                if norm(connector.inner_text()).casefold() != norm(match).casefold():
                    raise ToolError(f"Custom filter has no connector labeled {match!r}.", o.diagnose())
            add = only_visible(o, ".o_tree_editor_row > a[role=button]", dialog, "New Rule control")
            for index, specification in enumerate(rules[1:], 2):
                o._click_target(add)
                active_rules = o.visible(RULE, dialog, timeout=0)
                if len(active_rules) != index:
                    raise ToolError("Adding a filter rule did not create a new condition.", o.diagnose())
                self._edit_rule(active_rules[-1], *specification)
        self._apply_custom_filter(dialog)

    def _custom_filter_dialog(self):
        o = self.o
        self._ensure_list()
        self._open_search_menu()
        o._click_target(only_visible(o, ".o_add_custom_filter", o.page, "Custom Filter item"))
        return only_visible(o, f"{MODAL}:has(.o_tree_editor_condition)", o.page, "custom filter dialog", timeout=3)

    def filter_domain(self, domain):
        """Apply any Odoo domain through the code editor of the custom filter. Odoo shows that editor in developer mode only. The rule
        editor cannot replace it: it does not offer every field, `active` for one."""
        dialog = self._custom_filter_dialog()
        editor = only_visible(self.o, CODE_EDITOR, dialog, "domain code editor (developer mode)")
        editor.fill(repr(domain), timeout=3000)
        editor.blur(timeout=3000)
        self._apply_custom_filter(dialog)

    def _apply_custom_filter(self, dialog):
        o = self.o
        facets = o.page.locator(".o_searchview_facet")
        before = facets.count() if callable(getattr(facets, "count", None)) else None
        apply = only_visible(o, ".modal-footer .btn-primary", dialog, "custom filter Search button")
        from .search_stability import wait

        o.shot("Apply custom filter", [dialog, apply])
        o._click_target(apply)
        with suppress(Exception):
            dialog.wait_for(state="hidden", timeout=3000)
        if isinstance(before, int):
            end = time.time() + 2
            while time.time() < end and facets.count() == before:
                time.sleep(0.05)
        if dialog.is_visible():
            raise ToolError("The custom filter dialog stayed open after Search.", o.diagnose())
        wait(o)

    def _edit_rule(self, rule, field, operator, value):
        o = self.o
        o._click_target(only_visible(o, ".o_model_field_selector_value", rule, "field selector"))
        path, model = field.split("."), o.model
        for index, part in enumerate(path):
            button = "name" if index == len(path) - 1 else "relation"
            choice = f"{FIELD}[data-name='{part}'] .o_model_field_selector_popover_item_{button}"
            description = f"field choice for {part!r} in {field!r}"
            try:
                target = only_visible(o, choice, o.page, description)
            except ToolError:
                # The popover lists only the first fields: type the field's label (or its technical name) into its search box.
                spec = ((o.rpc.fields(model) or {}).get(part, {}) or {}) if model else {}
                try:    # the picker is in the screen's language; rpc.fields is not
                    from .locale import current_lang
                    shown = o.rpc.call(model, "fields_get", [[part]], {"attributes": ["string"], "context": {"lang": current_lang(o)}})
                    spec = {**spec, "string": (shown.get(part) or {}).get("string") or spec.get("string")}
                except Exception:
                    pass
                box = o.visible(".o_model_field_selector_popover input[type=text], .o_model_field_selector_popover_search input",
                                o.page, timeout=0)
                if not box:
                    raise
                box[0].fill(spec.get("string") or part, timeout=3000)
                o.settle()
                target = only_visible(o, choice, o.page, description)
            o._click_target(target)
            model = ((o.rpc.fields(model) or {}).get(part, {}) or {}).get("relation") if model and isinstance(model, str) else None
        operations = only_visible(o, f"{EDITOR}:nth-child(2) select", rule, "custom filter operator")
        options = operations.locator("option").evaluate_all("items => items.map(item => item.value)")
        choice = json.dumps(operator)
        if choice not in options:
            raise ToolError(f"Operator {operator!r} is unavailable for {field!r}. Available: {options}", o.diagnose())
        operations.select_option(value=choice, timeout=3000)
        if value is not None:
            control = only_visible(o, f"{EDITOR}:nth-child(3) input:is([type=text], [type=number], [type=date], [type=datetime-local])",
                              rule, "filter value input")
            if isinstance(value, date):
                with_time = isinstance(value, datetime)
                native = control.get_attribute("type") in {"date", "datetime-local"}
                value = value.isoformat() if native else o.data.format_date(value, with_time=with_time)
            control.fill(str(value), timeout=3000)
            control.blur(timeout=3000)

    def _favorite_rows(self, menu):
        o = self.o
        more = o.visible(".o_expand_shared_favorites", menu, timeout=0)
        if len(more) == 1:
            o._click_target(more[0])
        return o.visible(".o_favorite_item[role=menuitemcheckbox]", menu, timeout=0)

    def search_favorites(self):
        """Read saved search names and checked states from the Favorites menu."""
        with self._search_section("favorite") as menu:
            return [{"label": norm(row.inner_text()), "selected": row.get_attribute("aria-checked") == "true"}
                    for row in self._favorite_rows(menu)]

    def save_favorite(self, name, *, default=False, shared=False):
        """Save the current search as a favorite: private unless shared, optionally as a default filter."""
        o = self.o
        name = norm(name)
        if type(default) is not bool:
            raise ToolError("The default filter option requires True or False.")
        with self._search_section("favorite") as menu:
            if not name or any(norm(row.inner_text()) == name for row in self._favorite_rows(menu)):
                raise ToolError(f"Favorite name {name!r} is empty or already in use.", o.diagnose())
            add = only_visible(o, ".o_add_favorite", menu, "Save current search control")
            if add.get_attribute("aria-expanded") != "true":
                o._click_target(add)
            editor = add.locator("xpath=..")
            name_input = only_visible(o, ".o_accordion_values input[type=text]", editor, "favorite name")
            boxes = o.visible(".o_accordion_values input[type=checkbox]", editor, timeout=3)
            # Odoo 19 also offers "share with all users": pick the box whose label says default, else the first one (Odoo lists it first).
            named = [b for b in boxes if re.search(vocab.get("default_words"), norm(b.locator("xpath=..").inner_text()), re.I)]
            if len(named) == 1:
                default_box = named[0]
            elif boxes:
                default_box = boxes[0]
            else:
                raise ToolError("Expected one default filter checkbox, found 0.", o.diagnose())
            name_input.fill(name, timeout=3000)
            default_box.set_checked(default, timeout=3000)
            if shared:                                                    # the other box of the two
                others = [b for b in boxes if b is not default_box]
                if len(others) != 1:
                    raise ToolError(f"Expected one share checkbox, found {len(others)}.", o.diagnose())
                others[0].set_checked(True, timeout=3000)
            save = only_visible(o, ".o_save_favorite:enabled", editor, "Save favorite button")
            o.shot(f"Save search favorite {name}", [name_input, default_box])
            o.sent = True
            o._click_target(save)
            o.settle()

    def favorite(self, name, *, enabled=True):
        """Enable or disable a saved search by its exact visible name."""
        with self._search_section("favorite") as menu:
            row = self._named_search_item(self._favorite_rows(menu), name, "favorites")
            self._set_search_item(row, enabled, f"Favorite {name}")

    def delete_favorite(self, name, *, confirm=True):
        """Delete a saved search with the trash icon on its row in the favorites list, and answer the confirmation dialog."""
        o = self.o
        with self._search_section("favorite") as menu:
            row = self._named_search_item(self._favorite_rows(menu), name, "favorites")
            row.hover(timeout=3000)
            trash = only_visible(o, vocab.selector("favorite_delete"), row, "favorite delete icon")
            o.shot(f"Delete search favorite {name}", [row])
            o.sent = True
            o._click_target(trash)
            o.settle()
            o._answer_dialog(confirm, required=False)      # inside the menu context: its exit clicks the toggler, which a dialog would block

    def edit_search_favorite(self, name):
        """Open the saved filter's own Odoo form through its edit icon."""
        o = self.o
        with self._search_section("favorite") as menu:
            row = self._named_search_item(self._favorite_rows(menu), name, "favorites")
            row.hover(timeout=3000)
            if not o.visible(vocab.selector("favorite_edit"), row, timeout=1):
                raise ToolError(f"Favorite {name!r} has no edit icon: Odoo shows it only in developer mode (o.control.debug(True)); "
                                f"to remove the favorite use o.list.delete_favorite({name!r}).", o.diagnose())
            edit = only_visible(o, vocab.selector("favorite_edit"), row, "favorite Edit control")
            o.shot(f"Edit search favorite {name}", [row])
            o._click_target(edit)
            o._wait_view(".o_form_view")
