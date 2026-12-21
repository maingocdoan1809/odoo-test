"""Evidence checks for specific standard Odoo views."""
from datetime import date
from functools import cached_property

from .activity import Activity
from .chatter import Chatter
from .errors import ExpectFailed, ToolError, norm
from .debug_data import _MISSING, DebugData
from .mailsim import MailSim


class ViewChecks:
    @cached_property
    def activity(self):
        return Activity(self)

    @cached_property
    def debug_data(self):
        return DebugData(self)

    def expect_record_data(self, field, *, equals=_MISSING, contains=None):
        """Developer mode "Data": compare one field of the saved record as the server holds it."""
        return self.debug_data.expect(field, equals=equals, contains=contains)

    def expect_field_help(self, field, *, equals=None, contains=None, mode=None):
        """Tooltip of a field label (the "?" icon): its help text, read from the label itself."""
        return self.debug_data.expect_help(field, equals=equals, contains=contains, mode=mode)

    def expect_tooltip(self, field, *, equals=None, contains=None, mode=None):
        """Hover the field's label/'?' icon, wait for `.o-tooltip`, capture screenshot with tooltip visible, and assert text."""
        return self.debug_data.expect_tooltip(field, equals=equals, contains=contains, mode=mode)

    @cached_property
    def mail(self):
        return MailSim(self)

    @cached_property
    def chatter(self):
        return Chatter(self)

    def expect_chatter_message(self, text, *, search=False, note=None, visible=True):
        """Verify message text in the history or search results of the saved record."""
        matches = self.chatter._matching(text, search=search, note=note).all()
        return self._expect_view_value(f"Chatter message {text!r}", bool(matches), visible,
                                       matches or [self.chatter._root()])

    def expect_chatter_attachments(self, names):
        """Compare the exact file names displayed in the attachment panel."""
        expected = sorted(names)
        self.chatter._wait_attachment_count(len(expected))
        actual = sorted(self.chatter.attachments())
        return self._expect_view_value("Chatter attachments", actual, expected, [self.chatter._root()])

    def expect_following(self, enabled=True):
        """Check the signed-in user's Chatter subscription."""
        return self._expect_view_value("Follow current record", self.chatter.following(), enabled,
                                       [self.chatter._root()])
    def _expect_view_value(self, kind, actual, expected, targets):
        detail = f"{kind}: expected {expected!r}, got {actual!r}"
        if norm(actual) != norm(expected) and not (type(expected) in (int, float) and self._number(actual) == expected):
            self.shot(detail, targets, ok=False)
            raise ExpectFailed(detail, expected, actual)
        self._check(kind, detail, targets, expected=expected)
        return actual

    def expect_calendar_period(self, title):
        """Check the visible calendar period heading."""
        return self._expect_view_value("calendar_period", self.list.calendar_period(), title, [self.list._calendar()])

    def expect_calendar_date(self, on, *, scale=None):
        """Check that the requested rendered calendar scale contains a date."""
        try:
            day = date.fromisoformat(str(on))
        except ValueError:
            raise ToolError(f"Invalid calendar day {on!r}.") from None
        cells = self.list._calendar_date_cells(day, scale)
        return self._expect_view_value(f"Calendar date {day} in {scale or 'the current scale'}",
                                       bool(cells), True, cells or [self.list._calendar()])

    def expect_calendar_event(self, text, *, on=None, visible=True):
        """Check whether the selected period displays an event matching text and date."""
        matches = self.list._calendar_matches(text, on)
        return self._expect_view_value(f"Calendar event {text!r} on {on!r}", bool(matches), visible,
                                       matches or [self.list._calendar()])

    def expect_group_path(self, path, *, count=None, expanded=None):
        """Verify a grouped List header using its full parent-to-child path."""
        names = (norm(path),) if isinstance(path, str) else tuple(norm(name) for name in path)
        actual, header = self.list._group_path(names)
        if count is not None:
            self._expect_view_value(f"List group {names!r} count", actual, count, [header])
        if expanded is not None:
            self._expect_view_value(f"List group {names!r} expanded", self.list._group_expanded(header), expanded, [header])
        if count is None and expanded is None:
            self._check("list group path", f"Visible list group {names!r}", [header])

    def expect_kanban_card(self, text, *, group=None, visible=True):
        """Check a matching card in the main Kanban view or in the specified group."""
        target = self.list._kanban_scope(group)
        cards = self.list._kanban_cards(text, target)
        location = "Kanban view" if group is None else f"Kanban group {group!r}"
        if len(cards) > 1:
            raise ToolError(f"More than one {text!r} card appears in {location}.", self.diagnose())
        return self._expect_view_value(f"Card {text!r} in {location}", bool(cards), visible, cards or [target])

    def expect_kanban_group(self, name, *, expanded=None, loaded=None, remaining=None):
        """Verify the state of one visible Kanban column."""
        node = self.list._kanban_group(name)
        actual = self.list._kanban_group_state(node)
        self._expect_view_value("Kanban group", actual["name"], norm(name), [node])
        for key, value in {"expanded": expanded, "loaded": loaded, "remaining": remaining}.items():
            if value is not None:
                self._expect_view_value(f"Kanban {name!r} {key}", actual[key], value, [node])

    def expect_kanban_selected(self, text, *, group=None, selected=True):
        """Check the selected state on the targeted Kanban card."""
        card = self.list._kanban_card(text, group)
        return self._expect_view_value(f"Kanban selection for {text!r}", self.list._kanban_is_selected(card), selected, [card])

    def expect_favorite(self, text, field, *, enabled=True, group=None):
        """Check the star shown in a specific list row or Kanban card."""
        widget = self.list._favorite_widget(text, field, group)
        return self._expect_view_value(f"Favorite {text!r}", self.form._favorite_state(widget), enabled, [widget])

    def expect_kanban_color(self, text, label, *, group=None):
        """Check the color selected in one card's native palette."""
        with self.list._kanban_card_menu(text, group) as menu:
            selected = [(button, color) for button, color, active in self.list._kanban_color_buttons(menu) if active]
            return self._expect_view_value(f"Kanban color for {text!r}", [color for _, color in selected],
                                           [norm(label)], [button for button, _ in selected] or [menu])

    def expect_image(self, name, *, present=True, width=None, height=None):
        """Check an image's presence and optionally its intrinsic dimensions."""
        state = self.form.image_info(name)
        targets = [self.form._image_widget(name)]
        self._expect_view_value(f"Image {name!r} present", state["present"], present, targets)
        for dimension, value in {"width": width, "height": height}.items():
            if value is not None:
                self._expect_view_value(f"Image {name!r} {dimension}", state[dimension], value, targets)

    def expect_property(self, field, label, *, equals=None, visible=True):
        """Check a property within one named widget by its displayed label."""
        widget = self.form._properties_widget(field)
        matches = [item["value"] for item in self.form.properties(field) if item["label"] == norm(label)]
        if len(matches) > 1:
            raise ToolError(f"More than one property is labeled {label!r}.", self.diagnose())
        self._expect_view_value(f"Property {label!r} visible", bool(matches), visible, [widget])
        if visible and equals is not None:
            row = self.form._property_row(field, label)
            self._expect_view_value(f"Property {label!r}", matches[0], equals, [row])

    def expect_search_favorite(self, name, *, visible=True, selected=None):
        """Check one favorite and its checked state in the native search menu."""
        with self.list._search_section("favorite") as menu:
            rows = [row for row in self.list._favorite_rows(menu) if norm(row.inner_text()) == norm(name)]
            if len(rows) > 1:
                raise ToolError(f"More than one favorite is named {name!r}.", self.diagnose())
            self._expect_view_value(f"Favorite {name!r} visible", bool(rows), visible, rows or [menu])
            if visible and selected is not None:
                self._expect_view_value(f"Favorite {name!r} checked", rows[0].get_attribute("aria-checked") == "true",
                                       selected, rows)

    def expect_search_facet(self, value, *, visible=True):
        """Check for the exact displayed value in the control panel's search facets."""
        matches = self.list._facet_items(value)
        return self._expect_view_value(f"Search facet {value!r} visible", bool(matches), visible,
                                       matches or self.visible(".o_searchview", self.scope(), timeout=0))

    def expect_search_suggestions(self, field, query, *, includes, label=None):
        """Verify related-record labels in the expanded suggestion group before applying any facet."""
        from playwright.sync_api import TimeoutError as BrowserTimeout

        expected = [norm(value) for value in includes]
        if not expected or not all(expected):
            raise ToolError("Provide the expected search suggestion labels.")
        siblings, group = self.list._expand_related_search(field, query, label)
        options = siblings.and_(self.page.locator(".o_indent:visible"))
        try:
            options.first.wait_for(state="visible", timeout=3000)
        except BrowserTimeout:
            raise ToolError(f"Search suggestions for {group!r} did not finish opening.", self.diagnose()) from None
        visible_items = options.all()
        labels = [norm(item.inner_text()) for item in visible_items]
        missing = [value for value in expected if value not in labels]
        detail = f"Search suggestions for {group!r}: expected {expected!r}; visible {labels!r}"
        if missing:
            self.shot(detail, visible_items, ok=False)
            raise ExpectFailed(detail, expected, labels)
        self._check("search suggestions", detail, visible_items)
        return labels

    def expect_kanban_progress(self, group, label, *, count=None, active=None):
        """Check an Odoo Kanban progress segment and its active state."""
        item, state = self.list._kanban_segment(group, label)
        self._expect_view_value("Kanban progress segment", state["label"], norm(label), [item])
        for key, value in {"count": count, "active": active}.items():
            if value is not None:
                self._expect_view_value(f"Kanban {group!r} {label!r} {key}", state[key], value, [item])

    def expect_pivot_value(self, row, measure, *, equals, column=None):
        """Check a rendered Pivot cell with its row and measure headers."""
        cell = self.list._pivot_cell(row, measure, column)
        return self._expect_view_value(f"Pivot {row!r} / {measure!r}", cell.inner_text(), equals,
                                       [cell, cell.locator("xpath=../th")])

    def expect_graph_value(self, group, *, equals, series=None, share=None):
        """Check a data value shown by the active graph's tooltip."""
        cell, tooltip = self.list._graph_point(group, series)
        value, percentage = self.list._graph_value_and_share(cell)
        if share is not None:
            self._expect_view_value(f"Graph slice share for {group!r}", percentage, share, [tooltip])
        if isinstance(equals, str) and share is None:
            value = cell.inner_text()
        return self._expect_view_value(f"Graph {group!r} / {series!r}", value, equals, [tooltip])

    def expect_graph_settings(self, **settings):
        """Verify named settings from the active chart toolbar."""
        actual = self.list.graph_settings()
        if not settings or set(settings) - actual.keys():
            raise ToolError("Specify graph mode, sort, stacked or cumulative settings.", self.diagnose())
        root = self.list._view_one(".o_graph_renderer", "graph renderer")
        for key, value in settings.items():
            self._expect_view_value(f"Graph {key}", actual[key], value, [root])

    def expect_graph_legend(self, label, *, visible=True):
        """Verify the visibility state of a uniquely named legend entry."""
        actual = [item["visible"] for item in self.list.graph_legend() if norm(item["label"]) == norm(label)]
        canvas = self.list._view_one(".o_graph_renderer canvas", "rendered graph canvas")
        return self._expect_view_value(f"Graph legend {label!r}", actual, [visible], [canvas])

    def expect_pivot_header(self, axis, path, *, expanded=True):
        """Verify a Pivot group's current expanded or folded state."""
        header, actual = self.list._pivot_header(axis, path)
        return self._expect_view_value(f"Pivot {axis} header {path!r}", actual, expanded, [header])

    def expect_list_row(self, text, **fields):
        """Verify named cells belonging to one visible list row."""
        if not fields:
            raise ToolError("Supply the expected values of at least one technical column.")
        actual, targets = self.list._list_values(text, fields)
        for field, expected in fields.items():
            self._expect_view_value(f"List row {text!r} / {field}", actual[field], expected, targets)
        return actual

    def expect_hierarchy_node(self, text, *, visible=True):
        """Check a rendered hierarchy node for the requested record."""
        matches = self.list._hierarchy_matches(text)
        if len(matches) > 1:
            raise ToolError(f"More than one hierarchy node matches {text!r}.", self.diagnose())
        return self._expect_view_value(f"Hierarchy node {text!r}", bool(matches), visible,
                                       matches or [self.list._hierarchy_view()])

    def expect_picker_page(self, first, last, total):
        """Check the record picker's pager, independently of the parent screen."""
        pager = self.dialog._record_pager()
        return self._expect_view_value("record picker page", self.list._read_page(pager, True), (first, last, total), [pager])

    def expect_form_page(self, position, total):
        """Compare the visible form pager position and total."""
        pager = self.form._form_pager()
        return self._expect_view_value("form pager", self.list._read_page(pager, True), (position, position, total), [pager])

    def expect_embedded_page(self, field, first, last, total):
        """Verify the rendered range and total of the named embedded subview."""
        widget = self.form.lines._field(field)
        actual = self.form.lines.page_range(field, exact=True)
        return self._expect_view_value(f"Embedded page {field!r}", actual, (first, last, total), [widget])

    def expect_smart_button(self, label=None, *, field=None, value=None, visible=True, enabled=None):
        """Check a smart button's visible state, count or availability."""
        with self.form._smart_items() as buttons:
            matches = self.form._smart_matches(buttons, label, field)
            if len(matches) > 1:
                raise ToolError(f"More than one smart button matches {field or label!r}.", self.diagnose())
            targets = [button for button, _ in matches]
            self._expect_view_value(f"Smart button {field or label!r}", bool(matches), visible, targets)
            if matches:
                _, info = matches[0]
                if value is not None:
                    self._expect_view_value("Smart button counter", info["value"], value, targets)
                if enabled is not None:
                    self._expect_view_value("Smart button enabled", info["enabled"], enabled, targets)

    def expect_line_order(self, field, records):
        """Check the relative order of uniquely identified rows on the visible page."""
        lines = self.form.lines
        widget = lines._field(field)
        if isinstance(records, str) or len(records) < 2 or lines._kind(widget) != "list":
            raise ToolError("Provide at least two distinctive row texts from an embedded list.", self.diagnose())
        items = [lines._positioned_item(widget, ".o_data_row", text) for text in records]
        actual = [position for position, _ in items]
        return self._expect_view_value(f"Embedded row order for {field!r}", actual, sorted(set(actual)),
                                       [item for _, item in items])

    def expect_date_range(self, field, start=None, end=None):
        """Compare the rendered endpoints, or check that the date range is empty."""
        widget = self.form._date_range_widget(field)
        actual = self.form._date_range_values(widget)
        if (start, end) == (None, None):
            return self._expect_view_value(f"Date range {field!r} has a value", any(actual), False, [widget])
        if start is None or end is None:
            raise ToolError("Provide both date range endpoints or omit both to check for an empty range.", self.diagnose())
        with_time = self.form._type(field) == "datetime"
        expected = tuple(self.data.format_date(value, with_time) for value in (start, end))
        return self._expect_view_value(f"Date range {field!r}", actual, expected, [widget])

    def expect_status(self, field, label):
        """Verify the currently selected status bar step."""
        current = self.form._status_current(field)
        return self._expect_view_value(f"Status {field!r}", norm(current.inner_text()), label, [current])

    def expect_choice(self, field, label):
        """Check the visible selected badge or color label."""
        choice = self.control._selected_choice(field)
        actual = choice.get_attribute("aria-label") or choice.get_attribute("title") or choice.inner_text()
        return self._expect_view_value(f"Choice {field!r}", actual, label, [choice])

    def expect_options(self, field, *, equals):
        """Verify the exact set of labels rendered in a field's choice menu."""
        expected = sorted(norm(label) for label in equals)

        def check(labels, targets):
            return self._expect_view_value(f"Options for {field!r}", sorted(norm(label) for label in labels),
                                           expected, targets)

        return self.control._read_options(field, check, complete=True)

    def expect_panel_option(self, section, label, *, enabled=True):
        """Check a sidebar option's selected state."""
        option = self.list._panel_option(section, label)
        return self._expect_view_value(f"Search panel {section} / {label}", self.list._panel_active(option),
                                       enabled, [option])

    def expect_activity(self, summary, *, visible=True):
        """Check one pending chatter activity by exact summary."""
        matches = self.activity._matches(summary)
        if len(matches) > 1:
            raise ToolError(f"More than one pending activity is named {summary!r}.", self.diagnose())
        return self._expect_view_value(f"Pending activity {summary!r}", bool(matches), visible,
                                       matches or [self.activity._chatter()])

    def expect_activity_cell(self, record, activity_type, *, state):
        """Verify the UI state shown for one record and activity type."""
        cell = self.activity._grid_cell(record, activity_type)
        markers = {"planned", "today", "overdue", "done"} & set((cell.get_attribute("class") or "").split())
        if len(markers) == 1:
            actual = markers.pop()
        elif "o_activity_empty_cell" in (cell.get_attribute("class") or "").split():
            actual = "empty"
        else:
            raise ToolError("The activity cell has no recognizable visible state.", self.diagnose())
        return self._expect_view_value(f"Activity grid {record!r} / {activity_type!r}", actual, state, [cell])

    def expect_import_feedback(self, text, *, column=None):
        """Check import preview/validation text, optionally in one mapping row."""
        messages = self.list._import_feedback(column)
        matches = [message for message in messages if norm(text).casefold() in norm(message.inner_text()).casefold()]
        if not matches:
            actual = [norm(message.inner_text()) for message in messages]
            raise ExpectFailed(f"Import feedback did not show {text!r}.", text, actual)
        self._check("import_feedback", f"Import feedback contains {text!r}", matches)

    def expect_export_columns(self, fields):
        """Verify the technical export field order shown in the active dialog."""
        actual = self.dialog.export_columns()
        expected = list(fields)
        targets = self.visible(".o_right_field_panel", self.scope(), timeout=0)
        if actual != expected:
            detail = f"Export columns: expected {expected}, got {actual}"
            self.shot(detail, targets, ok=False)
            raise ExpectFailed(detail, expected, actual)
        self._check("export_columns", f"Export columns: {actual}", targets)
