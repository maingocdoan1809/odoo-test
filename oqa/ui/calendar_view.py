"""Native Odoo calendar navigation, event editing and visible evidence."""
from datetime import date, datetime, time

from .calendar_navigation import CalendarNavigation
from .errors import ToolError, norm
from .js import CALENDAR_POPOVER

QUICK_CALENDAR = ".o-calendar-quick-create"
TIME_LANES = ".fc-timegrid-slot-lane[data-time]"
MORE = ".fc-more-popover"


def _calendar_date(value):
    """Parse script inputs in the displayed calendar's local time."""
    try:
        result = date.fromisoformat(str(value))
    except ValueError:
        try:
            result = datetime.fromisoformat(str(value))
        except ValueError:
            raise ToolError(f"Invalid calendar date or time {value!r}.") from None
        if result.tzinfo is not None:
            raise ToolError("Use a local calendar time without a UTC offset.")
    return result


def _minute(value):
    return value.hour * 60 + value.minute


class CalendarView(CalendarNavigation):
    def calendar_filters(self):
        """Read available sidebar filter fields, labels and checked states."""
        return self._calendar_sidebar().locator(".o_calendar_filter:visible").evaluate_all("""sections =>
            Object.fromEntries(sections.map(section => [section.dataset.name,
                Array.from(section.querySelectorAll('.o_calendar_filter_item')).map(item => ({
                    label: item.querySelector('.o_cw_filter_title').textContent.trim(),
                    checked: item.querySelector('input[name=selection]').checked
                }))
            ]))
        """)

    def calendar_filter(self, field, label, *, enabled=True):
        """Toggle a named sidebar filter and wait for the timetable to reload."""
        o = self.o
        section = self._calendar_filter_section(field)
        self._set_calendar_filter_section(field, section, expanded=True)
        rows = [row for row in o.visible(".o_calendar_filter_item", section, timeout=1)
                if norm(row.locator(".o_cw_filter_title").text_content()) == norm(label)]
        if len(rows) != 1:
            raise ToolError(f"Expected one filter value {label!r} in {field!r}, found {len(rows)}.", o.diagnose())
        checkbox = self._view_one('input[name="selection"]', f"calendar filter {label!r} checkbox", rows[0])
        if checkbox.is_checked() != enabled:
            o.shot(f"{'Enable' if enabled else 'Disable'} calendar filter {field} {label}", [checkbox])
            self._calendar_set_checkbox(checkbox, enabled)

    def _calendar_set_checkbox(self, checkbox, enabled):
        o = self.o
        # The checkbox renders before Odoo's debounced fetch starts.
        route = f"/web/dataset/call_kw/{o.model}/search_read"
        with o.page.expect_response(lambda response: response.url.split("?")[0].endswith(route), timeout=5000):
            checkbox.set_checked(enabled, timeout=3000)
        o.settle()

    def calendar_filter_all(self, field, *, enabled=True):
        """Set every value in one Calendar sidebar filter section."""
        o = self.o
        section = self._calendar_filter_section(field)
        self._set_calendar_filter_section(field, section, expanded=True)
        main = self._view_one('input[name="select-all"]', "calendar filter Select All", section)
        values = 'input[name="selection"]'
        if not o.visible(values + (":not(:checked)" if enabled else ":checked"), section, timeout=0):
            return
        o.shot(f"{'Enable' if enabled else 'Disable'} all calendar filters in {field}", [section])
        if main.is_checked() != enabled:
            self._calendar_set_checkbox(main, enabled)
        else:
            # A partially enabled section already renders the header unchecked.
            for checkbox in o.visible(values, section, timeout=0):
                if checkbox.is_checked():
                    self._calendar_set_checkbox(checkbox, False)
        if o.visible(values + (":not(:checked)" if enabled else ":checked"), section, timeout=0):
            raise ToolError(f"Calendar filter section {field!r} did not reach the requested state.", o.diagnose())

    def calendar_events(self):
        """Read visible event labels and dates from the calendar surface."""
        return self._calendar().locator(".fc-event:visible").evaluate_all("""nodes => nodes.map(node => ({
            text: node.innerText.trim(), date: node.closest('[data-date]')?.dataset.date || null
        }))""")

    def _calendar_matches(self, text, on=None):
        on = _calendar_date(on) if on is not None else None
        calendar = self._calendar()
        day = on.date() if isinstance(on, datetime) else on
        overflow = calendar.locator(f'{MORE}[data-date="{day}"]:visible' if day else f"{MORE}:visible")
        surface = overflow if overflow.count() == 1 else calendar
        matches = [
            event for event in self.o.visible(".fc-event:not(.fc-event-mirror)", surface, timeout=0)
            if norm(text) and norm(text).casefold() in norm(event.inner_text()).casefold()
            and (day is None or event.evaluate("el => el.closest('[data-date]')?.dataset.date") == str(day))
        ]
        if not isinstance(on, datetime) or not matches:
            return matches
        _, _, y, tolerance = self._time_slot(on)
        return [event for event in matches if event.evaluate(
            """(el, [y, tolerance]) => {
                const harness = el.closest('.fc-timegrid-event-harness');
                return harness && Math.abs(harness.getBoundingClientRect().top - y) <= tolerance;
            }""", [y, tolerance])]

    def calendar_open(self, text, *, on=None):
        """Click the unique event matching visible text and optionally its date."""
        o = self.o
        records = self._calendar_matches(text, on)
        if len(records) != 1:
            raise ToolError(f"Found {len(records)} calendar events matching {text!r} on {on!r}.", o.diagnose())
        o.shot(f"Open calendar event {text}", records)
        o._click_target(records[0])
        o.settle()

    def _calendar_slot(self, on):
        try:
            day = date.fromisoformat(str(on)).isoformat()
        except ValueError:
            raise ToolError(f"Invalid calendar day {on!r}.") from None
        return self._view_one(f'td.fc-daygrid-day[data-date="{day}"] .fc-daygrid-day-frame',
                              f"all-day calendar cell for {day}", self._calendar())

    def calendar_more(self, on):
        """Open the visible overflow list for one day and read its event labels."""
        o = self.o
        day = _calendar_date(on)
        slot = self._calendar_slot(day)
        selector = f'{MORE}[data-date="{day}"]'
        calendar = self._calendar()
        if not o.visible(selector, calendar, timeout=0):
            link = self._view_one(".fc-daygrid-more-link", f"calendar More link for {day}", slot)
            o.shot(f"Show more calendar events on {day}", [link])
            o._click_target(link)
        overflow = self._view_one(selector, f"calendar overflow on {day}", calendar)
        return [norm(label) for label in overflow.locator(".fc-event:visible").all_inner_texts()]

    def calendar_year_day(self, on):
        """Open the Year view's event list for a marked day and read its titles."""
        day = _calendar_date(on)
        o = self.o
        cell = self._view_one(
            f'.fc-dayGridYear-view td.fc-daygrid-day[data-date="{day}"]:not(.fc-day-other):has(.fc-event)',
            f"marked Year calendar day {day}", self._calendar(),
        )
        o.shot(f"Open Year calendar day {day}", [cell])
        o._click_target(cell)
        panel = self._view_one(".o_cw_popover:has(.o_cw_popover_link)", f"Year events on {day}", o.page)
        return panel.locator(".o_cw_popover_link:visible").evaluate_all(
            "links => links.map(link => link.dataset.title || link.innerText.trim())")

    def calendar_year_open(self, on, title):
        """Open a uniquely titled record from the Year calendar's daily list."""
        o = self.o
        self.calendar_year_day(on)
        links = [link for link in o.visible(".o_cw_popover .o_cw_popover_link", o.page, timeout=0)
                 if norm(link.get_attribute("data-title")) == norm(title)]
        if len(links) != 1:
            raise ToolError(f"Expected one Year calendar event {title!r}, found {len(links)}.", o.diagnose())
        o.shot(f"Open Year calendar event {title}", links)
        o._click_target(links[0])
        o._wait_view(".o_form_view")

    def _time_slot(self, when, *, scroll=False):
        """Locate a time by interpolating the timetable's rendered slot rows."""
        if when.second or when.microsecond:
            raise ToolError("Use a whole minute for calendar times.")
        calendar = self._calendar()
        column = self._view_one(f'.fc-timegrid-col[data-date="{when.date()}"] .fc-timegrid-col-frame',
                                f"Day or Week column for {when.date()}", calendar)
        lanes = calendar.locator(f"{TIME_LANES}:visible")
        minutes = [_minute(time.fromisoformat(label)) for label in
                   lanes.evaluate_all("cells => cells.map(cell => cell.dataset.time)")]
        if len(minutes) < 2:
            raise ToolError("The Day or Week timetable has no usable time grid.", self.o.diagnose())
        interval = minutes[-1] - minutes[-2]
        minute = _minute(when)
        if not minutes[0] <= minute < minutes[-1] + interval:
            raise ToolError(f"{when!s} is outside the rendered timetable.", self.o.diagnose())
        index = max(i for i, start in enumerate(minutes) if start <= minute)
        lane = lanes.nth(index)
        if scroll:
            lane.scroll_into_view_if_needed(timeout=3000)
        box = lane.bounding_box()
        if not box:
            raise ToolError(f"The time row for {when!s} has no rendered position.", self.o.diagnose())
        width = (minutes + [minutes[-1] + interval])[index + 1] - minutes[index]
        y = box["y"] + box["height"] * (minute - minutes[index]) / width
        return column, lane, y, min(3, box["height"] / 5)

    def _time_point(self, when, *, end=False, scroll=True, free=False):
        if _minute(when) % 15:
            raise ToolError("Use a 15-minute boundary for the Day or Week timetable.")
        column, lane, y, pad = self._time_slot(when, scroll=scroll)
        box = column.bounding_box()
        if not box:
            raise ToolError(f"The Day or Week column for {when.date()} has no rendered position.", self.o.diagnose())
        y += -pad if end else pad
        x = column.evaluate("""(column, [left, width, y, free]) => {
            const day = column.closest('.fc-timegrid-col');
            const positions = free ? [0.5, 0.2, 0.8, 0.05, 0.95] : [0.5];
            return positions.map(fraction => left + width * fraction).find(x => {
                const hit = document.elementFromPoint(x, y);
                return (hit?.closest('.fc-timegrid-col') === day || hit?.matches('.fc-timegrid-slot-lane')) &&
                    (!free || !hit?.closest('.fc-event'));
            }) ?? null;
        }""", [box["x"], box["width"], y, free])
        if x is None:
            guidance = " Apply a calendar search for the test records to isolate the slot." if free else ""
            raise ToolError(f"The timetable point for {when!s} is outside the visible grid or covered.{guidance}",
                            self.o.diagnose())
        return x, y

    def _calendar_pointer_drag(self, start, finish):
        mouse = self.o.page.mouse
        mouse.move(*start)
        mouse.down()
        try:
            mouse.move(*finish, steps=12)
        finally:
            mouse.up()

    def calendar_new(self, on, *, until=None, form=False, search=None):
        """Select a date or timed range. An optional (field, value) scopes the calendar with its search bar."""
        o = self.o
        start = _calendar_date(on)
        end = _calendar_date(until) if until is not None else None
        if end is not None and (type(start) is not type(end) or end <= start
                                or isinstance(start, datetime) and end.date() != start.date()):
            raise ToolError("Use increasing dates, or increasing local times on one day.")
        if search is not None:
            if not isinstance(search, (tuple, list)) or len(search) != 2 or not all(isinstance(v, str) and v.strip() for v in search):
                raise ToolError("Calendar search requires a field name and a nonempty search value.")
            self._calendar()
            self.search(*search)
        if isinstance(start, datetime):
            _, lane, _, _ = self._time_slot(start, scroll=True)
            o.shot(f"Create calendar event on {on}", [lane])
            start_xy = self._time_point(start, free=True)
            end_xy = self._time_point(end, end=True) if end else None
            if end_xy:
                start_xy = self._time_point(start, scroll=False, free=True)
            if end_xy:
                self._calendar_pointer_drag(start_xy, end_xy)
            else:
                o.page.mouse.click(*start_xy)
        else:
            slot = self._calendar_slot(start)
            position = {"x": 6, "y": 25}
            if end is None:
                o.shot(f"Create calendar event on {on}", [slot])
                slot.click(position=position, timeout=3000)
            else:
                last_slot = self._calendar_slot(end)
                o.shot(f"Select calendar dates from {start} to {end}", [slot, last_slot])
                slot.drag_to(last_slot, source_position=position, target_position=position, timeout=5000)
        o.settle()
        self._view_one(f".modal:has(.o_form_view), .modal:has({QUICK_CALENDAR}), .o_form_view:not(.modal *)",
                       "calendar creation editor", o.page, timeout=4)
        if form and o.visible(QUICK_CALENDAR, o.scope(), timeout=0):
            edit = self._view_one(".o-calendar-quick-create--edit-btn", "calendar quick Edit button")
            o.shot("Expand calendar editor to the full form", [edit])
            o._click_target(edit)
            o._wait_view(".o_form_view")

    def calendar_quick_create(self, on, title):
        """Create an event with Odoo's quick calendar dialog when available."""
        o = self.o
        self.calendar_new(on)
        editor = self._view_one(".o-calendar-quick-create--input", "calendar quick-create title")
        editor.fill(str(title), timeout=3000)
        button = self._view_one(".o-calendar-quick-create--create-btn", "calendar quick Create button")
        o.shot(f"Create calendar event {title}", [editor, button])
        o._click_target(button)
        o.settle()

    def calendar_drag(self, text, source, destination):
        """Move a draggable event to another visible date or a Day/Week time."""
        o = self.o
        source, destination = _calendar_date(source), _calendar_date(destination)
        if source == destination or type(source) is not type(destination):
            raise ToolError("Choose different dates or different timed slots of the same kind.")
        if isinstance(source, datetime) and (_minute(source) % 15 or source.second or source.microsecond):
            raise ToolError("Choose a source time on a 15-minute boundary.")
        events = self._calendar_matches(text, source)
        if len(events) != 1 or "fc-event-draggable" not in (events[0].get_attribute("class") or "").split():
            raise ToolError(f"Expected one draggable event {text!r} on {source!s}.", o.diagnose())
        o.shot(f"Move calendar event {text} to {destination}", events)
        if isinstance(source, datetime):
            target = self._time_point(destination)
            _, _, y, pad = self._time_slot(source)
            self._drag_timed_event(events[0], target, y=y + 2.5 * pad, body=True)
        else:
            target = self._calendar_slot(destination)
            events[0].drag_to(target, target_position={"x": 8, "y": 25}, timeout=5000)
        o.settle()
        if len(self._calendar_matches(text, destination)) != 1:
            raise ToolError(f"Event {text!r} did not appear on {destination!s}.", o.diagnose())

    def _drag_timed_event(self, element, target, *, y, body=False):
        box = element.bounding_box()
        if not box:
            raise ToolError("The calendar drag handle has no visible position.", self.o.diagnose())
        x = box["x"] + box["width"] / 2
        reachable = element.evaluate("""(el, [x, y, body]) => {
            const hit = document.elementFromPoint(x, y);
            return el.contains(hit) && (!body || !hit.closest('.fc-event-resizer'));
        }""", [x, y, body])
        if not reachable:
            raise ToolError("The source event or its handle is outside the visible timetable.", self.o.diagnose())
        self._calendar_pointer_drag((x, y), target)

    def calendar_resize(self, text, *, on, until=None, since=None):
        """Resize a timed event through its start or end handle on the same day."""
        o = self.o
        if (since is None) == (until is None):
            raise ToolError("Specify one new start (since) or new end (until).")
        end_handle = until is not None
        start, destination = _calendar_date(on), _calendar_date(until if end_handle else since)
        if (not isinstance(start, datetime) or not isinstance(destination, datetime) or destination.date() != start.date()
                or (end_handle and destination <= start)):
            raise ToolError("Use times on the same day and keep the end after the start.")
        events = self._calendar_matches(text, start)
        if len(events) != 1:
            raise ToolError(f"Expected one timed event {text!r} at {start!s}.", o.diagnose())
        event = events[0]
        unchanged = self._calendar_ends_at(event, destination) if end_handle else start == destination
        if unchanged:
            return
        edge = "end" if end_handle else "start"
        o.shot(f"Resize calendar event {text} {edge} to {destination}", events)
        self._time_slot(destination, scroll=True)
        event.hover(timeout=3000)
        target = self._time_point(destination, end=end_handle, scroll=False)
        if not end_handle and event.evaluate(
                "(el, y) => el.closest('.fc-timegrid-event-harness').getBoundingClientRect().bottom <= y", target[1]):
            raise ToolError("The new start must be before the current end.", o.diagnose())
        handle = self._view_one(f".fc-event-resizer-{edge}", f"calendar {edge} resize handle", event)
        bounds = handle.bounding_box()
        if not bounds:
            raise ToolError(f"The native {edge} handle has no rendered position.", o.diagnose())
        self._drag_timed_event(handle, target, y=bounds["y"] + bounds["height"] * (0.25 if end_handle else 0.75))
        o.settle()
        events = self._calendar_matches(text, start if end_handle else destination)
        if len(events) != 1 or (end_handle and not self._calendar_ends_at(events[0], destination)):
            raise ToolError(f"Event {text!r} did not {edge} at {destination!s}.", o.diagnose())

    def _calendar_ends_at(self, event, when):
        _, _, y, tolerance = self._time_slot(when)
        return event.evaluate("""(el, [y, tolerance]) => {
            const harness = el.closest('.fc-timegrid-event-harness');
            return harness && Math.abs(harness.getBoundingClientRect().bottom - y) <= tolerance;
        }""", [y, tolerance])

    def calendar_edit(self, text, *, on=None):
        """Open the event's Edit/View form through its standard popover."""
        o = self.o
        self.calendar_open(text, on=on)
        popover = self._view_one(CALENDAR_POPOVER, "calendar event popover", o.page)
        button = self._view_one(".o_cw_popover_edit", "calendar event Edit/View control", popover)
        o.shot(f"Open the form of calendar event {text}", [button])
        o._click_target(button)
        o._wait_view(".o_form_view")

    def calendar_details(self, text, *, on=None):
        """Open a Calendar event popover and read its visible details."""
        o = self.o
        self.calendar_open(text, on=on)
        popover = self._view_one(CALENDAR_POPOVER, "calendar event popover", o.page)

        def body_text(selector):
            return norm(" ".join(popover.locator(f"{selector}:visible").all_inner_texts()))

        fields = []
        for widget in o.visible(".o_cw_popover_field .o_field_widget[name]", popover, timeout=0):
            name = widget.get_attribute("name")
            fields.append({"name": name, "value": norm(o.form.read(name, widget))})
        return {"title": body_text(":is(.popover-header [data-tooltip], .modal-title)"),
                "date": body_text("li:has(> .fa-calendar)"),
                "time": body_text("li:has(> .fa-clock-o)"),
                "fields": fields, "can_delete": bool(o.visible(".o_cw_popover_delete", popover, timeout=0))}

    def calendar_close_details(self):
        """Close the open event popover through its own Close control."""
        o = self.o
        popover = self._view_one(CALENDAR_POPOVER, "calendar event popover", o.page)
        button = self._view_one(".o_cw_popover_close, .modal-header .btn-close", "calendar event Close control", popover)
        o._click_target(button)
        popover.wait_for(state="hidden", timeout=3000)

    def calendar_delete(self, text, *, on=None, confirm):
        """Open an event's Delete confirmation and verify its outcome on the calendar."""
        o = self.o
        if type(confirm) is not bool:
            raise ToolError("Set confirm to True or False to answer the calendar deletion dialog.")
        self.calendar_open(text, on=on)
        popover = self._view_one(CALENDAR_POPOVER, "calendar event popover", o.page)
        button = self._view_one(".o_cw_popover_delete", "calendar event Delete control", popover)
        o.shot(f"Open Delete for calendar event {text}", [popover, button])
        o._click_target(button)
        o._answer_dialog(confirm)
        if bool(self._calendar_matches(text, on)) == confirm:
            raise ToolError(f"Calendar event {text!r} did not reflect the deletion choice.", o.diagnose())
