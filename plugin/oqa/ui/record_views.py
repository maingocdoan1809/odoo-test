"""Record interactions in the standard Odoo Kanban view."""
import re
from contextlib import contextmanager

from .controls import matches_label
from .errors import ToolError, norm
from .js import KANBAN_CARDS, TOP_LEVEL

GROUPS = f".o_kanban_view{TOP_LEVEL} .o_kanban_group"
KANBAN = f".o_kanban_view{TOP_LEVEL}"
SELECTED_CARD = "o_record_selected"
LOAD_MORE = ".o_kanban_load_more button"
PROGRESS_SEGMENT = ".o_kanban_header .o_column_progress [role=progressbar][aria-valuenow]"
CARD_MENU_ITEMS = "[role=menuitem], .dropdown-item"
CARD_COLORS = ".o_field_kanban_color_picker .o_kanban_colorpicker button[aria-label]"
CARD_SELECTION_POINT = """card => {
    const box = card.getBoundingClientRect();
    const x0 = box.left + card.clientLeft;
    const y0 = box.top + card.clientTop;
    const controls = 'a, button, input, textarea, select, label, [role=button], [contenteditable=true], '
        + '.dropdown, .oe_kanban_action, [data-bs-toggle]';
    for (const [x, y] of [[4, 4], [8, 8], [card.clientWidth / 2, 8], [8, card.clientHeight / 2]]) {
        const hit = document.elementFromPoint(x0 + x, y0 + y);
        if (card.contains(hit) && !hit.closest(controls)) {
            return { x, y };
        }
    }
    return null;
}"""

class RecordViews:
    def _view_one(self, selector, description, root=None, *, timeout=1):
        o = self.o
        items = o.visible(selector, root or o.scope(), timeout=timeout)
        if len(items) != 1:
            raise ToolError(f"Expected one {description}, found {len(items)}.", o.diagnose())
        return items[0]

    def _kanban_group(self, name):
        o = self.o
        groups = o.visible(GROUPS, o.scope(), timeout=0)
        items = [group for group in groups if self._kanban_group_name(group) == norm(name)]
        if len(items) != 1:
            raise ToolError(f"Found {len(items)} Kanban groups named {name!r}.", o.diagnose())
        return items[0]

    @staticmethod
    def _kanban_group_name(group):
        return norm(group.locator(".o_column_title").evaluate(
            "el => el.querySelector('.text-truncate')?.innerText || el.childNodes[0]?.textContent"
        ))

    def _kanban_group_state(self, group):
        o = self.o
        expanded = "o_column_folded" not in (group.get_attribute("class") or "").split()
        more = o.visible(LOAD_MORE, group, timeout=0)
        remaining = 0 if expanded else None
        if expanded and more:
            count = re.search(r"\([^\d()]*(\d+)[^\d()]*\)\s*$", more[0].inner_text())
            remaining = int(count.group(1)) if count else None
        return {"name": self._kanban_group_name(group), "expanded": expanded,
                "loaded": len(o.visible(KANBAN_CARDS, group, timeout=0)),
                "remaining": remaining, "can_load_more": expanded and len(more) == 1 and more[0].is_enabled()}

    def kanban_groups(self):
        """Read each rendered group and its available record batch."""
        o = self.o
        self._view_one(KANBAN, "main Kanban view")
        return [self._kanban_group_state(group) for group in o.visible(GROUPS, o.scope(), timeout=0)]

    def kanban_load_more(self, name):
        """Load the next batch of cards in one expanded group."""
        o = self.o
        group = self._kanban_group(name)
        before = self._kanban_group_state(group)
        if not before["can_load_more"]:
            raise ToolError(f"Kanban group {name!r} has no available Load more control.", o.diagnose())
        button = self._view_one(LOAD_MORE, "Kanban Load more button", group)
        o.shot(f"Load more cards in {name}", [button])
        o._click_target(button)
        o.settle()
        after = self._kanban_group_state(self._kanban_group(name))
        if after["loaded"] <= before["loaded"]:
            raise ToolError(f"Kanban group {name!r} did not load more cards.", o.diagnose())
        return after

    def _kanban_cards(self, text, root):
        return [card for card in self.o.visible(KANBAN_CARDS, root, timeout=0)
                if norm(text) and norm(text).casefold() in norm(card.inner_text()).casefold()]

    def _kanban_scope(self, group):
        return self._kanban_group(group) if group is not None else self._view_one(KANBAN, "main Kanban view")

    def _kanban_card(self, text, group=None):
        root = self._kanban_scope(group)
        cards = self._kanban_cards(text, root)
        if len(cards) != 1:
            raise ToolError(f"Found {len(cards)} Kanban cards matching {text!r}.", self.o.diagnose())
        return cards[0]

    @staticmethod
    def _kanban_is_selected(card):
        return SELECTED_CARD in (card.get_attribute("class") or "").split()

    def kanban_selected(self, text, *, group=None):
        """Read the selection state of one uniquely identified card."""
        return self._kanban_is_selected(self._kanban_card(text, group))

    def _favorite_widget(self, text, field, group):
        o = self.o
        card_view = group is not None or o.visible(KANBAN, o.scope(), timeout=0)
        root = self._kanban_card(text, group) if card_view else self._inline_cell(self._find_list_row(text), field)
        widgets = [widget for widget in o.visible(".o_field_boolean_favorite", root, timeout=0)
                   if not card_view or widget.get_attribute("name") == field]
        if len(widgets) != 1:
            raise ToolError(f"Expected one favorite field {field!r} on record {text!r}.", o.diagnose())
        return widgets[0]

    def favorite_state(self, text, field, *, group=None):
        """Read a favorite star in a particular list row or Kanban card."""
        return self.o.form._favorite_state(self._favorite_widget(text, field, group))

    def set_favorite(self, text, field, *, enabled=True, group=None):
        """Set a native favorite widget without opening the record."""
        self.o.form._set_favorite(self._favorite_widget(text, field, group), enabled)

    def kanban_select(self, text, *, group=None, selected=True):
        """Set a card's selection through Odoo's native Alt-click interaction."""
        o = self.o
        card = self._kanban_card(text, group)
        if self._kanban_is_selected(card) == selected:
            return
        o.shot(f"{'Select' if selected else 'Deselect'} Kanban card {text}", [card])
        card.scroll_into_view_if_needed(timeout=3000)
        position = card.evaluate(CARD_SELECTION_POINT)
        if position is None:
            raise ToolError(f"No visible selection area on Kanban card {text!r}.", o.diagnose())
        card.click(modifiers=["Alt"], position=position, timeout=3000)
        o.settle()
        if self.kanban_selected(text, group=group) != selected:
            raise ToolError(f"Kanban card {text!r} did not change selection.", o.diagnose())

    def _kanban_progress(self, name):
        """Read the visible segments and their associated controls in a column."""
        o = self.o
        group = self._kanban_group(name)
        result = []
        for segment in o.visible(PROGRESS_SEGMENT, group, timeout=1):
            count = int(segment.get_attribute("aria-valuenow"))
            tooltip = norm(segment.get_attribute("data-tooltip"))
            label = tooltip.removeprefix(f"{count} ").strip()
            result.append((segment, {"label": label, "count": count,
                                     "total": int(segment.get_attribute("aria-valuemax")),
                                     "active": "progress-bar-striped" in (segment.get_attribute("class") or "").split()}))
        return result

    def kanban_progress(self, group):
        """Discover the visible progress filters, their counts and active state."""
        return [details for _, details in self._kanban_progress(group)]

    def _kanban_segment(self, group, label):
        matches = [(item, state) for item, state in self._kanban_progress(group) if state["label"] == norm(label)]
        if len(matches) != 1:
            raise ToolError(f"Found {len(matches)} Kanban progress segments named {label!r} in {group!r}.",
                            self.o.diagnose())
        return matches[0]

    def kanban_filter_progress(self, group, label, *, enabled=True):
        """Set the native progress-bar filter for one Kanban column."""
        from playwright.sync_api import expect

        item, details = self._kanban_segment(group, label)
        if details["active"] == enabled:
            return
        o = self.o
        o.shot(f"{'Apply' if enabled else 'Clear'} Kanban progress filter {label} in {group}", [item])
        o._click_target(item)
        striped = re.compile(r"\bprogress-bar-striped\b")
        if enabled:
            expect(item).to_have_class(striped, timeout=5000)
        else:
            expect(item).not_to_have_class(striped, timeout=5000)
        o.settle()

    def kanban_group(self, name, *, expanded=True):
        """Fold or unfold a named Kanban group using its own header."""
        o = self.o
        group = self._kanban_group(name)
        folded = "o_column_folded" in (group.get_attribute("class") or "").split()
        if expanded != folded:
            return
        if expanded:
            target = self._view_one(".o_column_unfold", "Kanban Unfold control", group)
        else:
            self._view_one(".o_kanban_header", "Kanban group header", group).hover(timeout=3000)
            settings = self._view_one(".o_group_config button", "Kanban group settings", group)
            if settings.get_attribute("aria-expanded") != "true":
                o._click_target(settings)
            target = self._view_one(".o-dropdown--group-config-menu .o_kanban_toggle_fold", "Kanban Fold control", o.page)
        o.shot(f"{'Unfold' if expanded else 'Fold'} Kanban group {name}", [target])
        o._click_target(target)
        o.settle()
        now_folded = "o_column_folded" in (self._kanban_group(name).get_attribute("class") or "").split()
        if expanded == now_folded:
            raise ToolError(f"Kanban group {name!r} did not change its fold state.", o.diagnose())

    @contextmanager
    def _kanban_card_menu(self, text, group):
        o = self.o
        card = self._kanban_card(text, group)
        card.hover(timeout=3000)
        button = self._view_one(".o_dropdown_kanban button", "Kanban card menu", card)
        url = o.page.url
        opened = button.get_attribute("aria-expanded") != "true"
        try:
            if opened:
                o._click_target(button)
            yield self._view_one(".o-dropdown--kanban-record-menu", "open Kanban card action menu", o.page)
        finally:
            if opened and o.page.url == url and button.count() and button.get_attribute("aria-expanded") == "true":
                o._click_target(button)

    def kanban_actions(self, text, *, group=None):
        """Read the available labels and enabled states in one card's own menu."""
        with self._kanban_card_menu(text, group) as menu:
            items = self.o.visible(CARD_MENU_ITEMS, menu, timeout=0)
            return [{"label": label, "enabled": self.o.control._enabled(item)}
                    for item in items if (label := norm(item.inner_text() or item.get_attribute("aria-label")))]

    def kanban_action(self, text, label, *, group=None):
        """Choose an exact action from the menu of one Kanban card."""
        o = self.o
        with self._kanban_card_menu(text, group) as menu:
            items = o.visible(CARD_MENU_ITEMS, menu, timeout=0)
            matches = [item for item in items
                       if matches_label(item, norm(label).casefold()) and o.control._enabled(item)]
            if len(matches) != 1:
                raise ToolError(f"Found {len(matches)} enabled actions named {label!r} in card {text!r}.", o.diagnose())
            o.shot(f"Kanban {text} > {label}", matches)
            o._click_target(matches[0])
            o.settle()
            o._sync_model()

    def _kanban_color_buttons(self, menu):
        return [(button, norm(button.get_attribute("aria-label")),
                 "active" in (button.get_attribute("class") or "").split())
                for button in self.o.visible(CARD_COLORS, menu, timeout=0)]

    def kanban_color_options(self, text, *, group=None):
        """Read the palette and selected color in one Kanban card menu."""
        with self._kanban_card_menu(text, group) as menu:
            return [{"label": label, "selected": selected}
                    for _, label, selected in self._kanban_color_buttons(menu)]

    def kanban_set_color(self, text, label, *, group=None):
        """Set a displayed color from the card menu and verify the saved selection."""
        o = self.o
        with self._kanban_card_menu(text, group) as menu:
            options = [(button, selected) for button, name, selected in self._kanban_color_buttons(menu)
                       if name == norm(label) and button.is_enabled()]
            if len(options) != 1:
                raise ToolError(f"Expected one Kanban color {label!r} on {text!r}.", o.diagnose())
            button, selected = options[0]
            if selected:
                return
            o.shot(f"Set Kanban color on {text} to {label}", [button])
            o._click_target(button)
            o.settle()
        if not any(item["selected"] and item["label"] == norm(label)
                   for item in self.kanban_color_options(text, group=group)):
            raise ToolError(f"Kanban color {label!r} was not selected on {text!r}.", o.diagnose())

    def _kanban_quick_open(self, group):
        o = self.o
        node = self._kanban_group(group)
        if not o.visible(".o_kanban_quick_create", node, timeout=0):
            active = o.visible(".o_kanban_quick_create", o.scope(), timeout=0)
            if active:
                raise ToolError("Finish the quick editor in the other Kanban group first.", o.diagnose())
            add = self._view_one(".o_kanban_quick_add", "group Quick add button", node)
            o._click_target(add)
        return node, self._view_one(".o_kanban_quick_create", "Kanban quick editor", node)

    def kanban_quick_fields(self, group):
        """Open a group's quick editor and read its editable technical field names."""
        _, form = self._kanban_quick_open(group)
        selector = ".o_field_widget[name]:not(.o_readonly_modifier)"
        return list(dict.fromkeys(field.get_attribute("name")
                                  for field in self.o.visible(selector, form, timeout=0)))

    def kanban_quick_discard(self, group):
        """Close the group's active quick editor without saving."""
        o = self.o
        form = self._view_one(".o_kanban_quick_create", "Kanban quick editor", self._kanban_group(group))
        cancel = self._view_one(".o_kanban_cancel", "quick editor Discard control", form)
        o.shot(f"Discard quick editor in Kanban group {group}", [form, cancel])
        o._click_target(cancel)
        form.wait_for(state="hidden", timeout=3000)

    def kanban_quick_create(self, group, **fields):
        """Create a record through an available Kanban group quick editor."""
        o = self.o
        node, form = self._kanban_quick_open(group)
        previous, o.form.row = o.form.row, form
        try:
            o.form.set(**fields)
            save = self._view_one(".o_kanban_add:enabled", "quick create Add button", form)
            o.shot(f"Quick create in Kanban group {group}", [form, save])
            o._click_target(save)
            o.settle()
        finally:
            o.form.row = previous
        if o.visible(".o_kanban_quick_create .o_field_invalid", node, timeout=0) or o.scope() is not o.page:
            raise ToolError("Odoo did not accept the Kanban quick creation.", o.diagnose())

    def kanban_move(self, text, source, destination):
        """Drag one eligible card between visible groups and verify its destination."""
        o = self.o
        if norm(source) == norm(destination):
            raise ToolError("Kanban source and destination must be different groups.")
        origin = self._kanban_group(source)
        target = self._kanban_group(destination)
        cards = self._kanban_cards(text, origin)
        if len(cards) != 1 or "o_draggable" not in (cards[0].get_attribute("class") or "").split():
            raise ToolError(f"Expected one draggable card matching {text!r} in {source!r}.", o.diagnose())
        if "o_column_folded" in (target.get_attribute("class") or "").split():
            raise ToolError(f"Cannot drop into folded Kanban group {destination!r}.", o.diagnose())
        card = cards[0]
        o.shot(f"Move {text} from {source} to {destination}", [card])
        card.scroll_into_view_if_needed(timeout=3000)
        box, end, header = card.bounding_box(), target.bounding_box(), target.locator(".o_kanban_header").bounding_box()
        viewport = o.page.viewport_size
        if not box or not end or not header or not viewport:
            raise ToolError("The Kanban card or destination has no visible drop area.", o.diagnose())
        x, y = box["x"] + box["width"] / 2, box["y"] + min(box["height"] / 2, 25)
        dx, dy = end["x"] + end["width"] / 2, header["y"] + header["height"] + 12
        if not (0 < dx < viewport["width"] and 0 < dy < viewport["height"]):
            raise ToolError(f"Kanban groups must be visible together to move a card to {destination!r}.", o.diagnose())
        mouse = o.page.mouse
        mouse.move(x, y)
        mouse.down()
        try:
            mouse.move(x, y + 10, steps=4)
            mouse.move(dx, dy, steps=24)
        finally:
            mouse.up()
        o.settle()
        if len(self._kanban_cards(text, self._kanban_group(destination))) != 1:
            raise ToolError(f"The card did not enter Kanban group {destination!r}.", o.diagnose())
