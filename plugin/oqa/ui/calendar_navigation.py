"""Navigation through the standard Calendar toolbar and sidebar date picker."""
import re
from datetime import date

from .errors import ToolError, norm
from .js import TOP_LEVEL

CALENDAR = f".o_calendar_view{TOP_LEVEL}"
CALENDAR_SCALES = {"day": "timeGridDay", "week": "timeGridWeek", "month": "dayGridMonth", "year": "dayGridYear"}
MONTH_DAY = ".fc-dayGridMonth-view td.fc-daygrid-day[data-date]:not(.fc-day-other)"


class CalendarNavigation:
    def _calendar(self):
        return self._view_one(CALENDAR, "main calendar")

    def calendar_period(self):
        """Read the rendered heading for the current calendar period."""
        return norm(self._view_one(".o_calendar_header h5", "calendar period", self._calendar()).inner_text())

    def calendar_move(self, direction):
        """Navigate to next, previous, or today's period."""
        button = {"next": "next", "previous": "prev", "today": "today"}.get(direction)
        if button is None:
            raise ToolError("Calendar direction must be next, previous, or today.")
        control = self._view_one(f".o_calendar_button_{button}", f"calendar {direction} button", self._calendar())
        self.o.shot(f"Calendar {direction}", [control])
        self.o._click_target(control)
        self.o.settle()
        return self.calendar_period()

    def calendar_scale(self, scale):
        """Select an available calendar scale by its technical key."""
        if scale not in CALENDAR_SCALES:
            raise ToolError(f"Unknown calendar scale {scale!r}.")
        o = self.o
        toggle = self._view_one(".scale_button_selection", "calendar scale selector", self._calendar())
        if toggle.get_attribute("aria-expanded") != "true":
            o._click_target(toggle)
        option = self._view_one(f".o_scale_button_{scale}", f"calendar scale {scale}", o.page)
        o.shot(f"Calendar scale {scale}", [option])
        o._click_target(option)
        o.settle()

    def _calendar_sidebar(self):
        o = self.o
        calendar = self._calendar()
        if not o.visible(".o_calendar_sidebar", calendar, timeout=0):
            toggle = self._view_one(".o_sidebar_toggler button", "calendar sidebar toggle", calendar)
            o._click_target(toggle)
        return self._view_one(".o_calendar_sidebar", "calendar sidebar", calendar)

    def _calendar_filter_section(self, field):
        if not re.fullmatch(r"[A-Za-z_]\w*", field):
            raise ToolError(f"Invalid calendar filter field {field!r}.")
        return self._view_one(f'.o_calendar_filter[data-name="{field}"]',
                              f"calendar filter section {field!r}", self._calendar_sidebar())

    def _set_calendar_filter_section(self, field, section, *, expanded):
        o = self.o
        selector = ".o_cw_filter_collapse_icon.fa-caret-left"
        collapsed = bool(o.visible(selector, section, timeout=0))
        if collapsed == expanded:
            title = self._view_one(".o_calendar_filter_items_checkall label", f"calendar filter {field} title", section)
            o.shot(f"{'Expand' if expanded else 'Fold'} calendar filter {field}", [title])
            o._click_target(title)
            o.settle()
            if bool(o.visible(selector, section, timeout=0)) == expanded:
                raise ToolError(f"Calendar filter section {field!r} did not change fold state.", o.diagnose())

    def calendar_filter_expand(self, field, *, expanded=True):
        """Fold or expand the values in one sidebar filter section."""
        self._set_calendar_filter_section(field, self._calendar_filter_section(field), expanded=expanded)

    def _calendar_month_distance(self, target):
        cells = self._calendar().locator(f"{MONTH_DAY}:visible")
        if not cells.count():
            raise ToolError("The calendar has no visible month grid.", self.o.diagnose())
        first = date.fromisoformat(cells.first.get_attribute("data-date"))
        return (target.year - first.year) * 12 + target.month - first.month

    def _calendar_date_cells(self, day, scale=None):
        if scale is not None and scale not in CALENDAR_SCALES:
            raise ToolError(f"Unknown calendar scale {scale!r}.")
        view = f".fc-{CALENDAR_SCALES[scale]}-view " if scale else ""
        grid = f'{view}:is(.fc-daygrid-day:not(.fc-day-other), .fc-timegrid-col)[data-date="{day}"]'
        return self.o.visible(grid, self._calendar(), timeout=2)

    def calendar_goto(self, on, *, scale="day"):
        """Navigate to a date using Odoo's Calendar sidebar and select a scale."""
        o = self.o
        try:
            target = date.fromisoformat(str(on))
        except ValueError:
            raise ToolError(f"Invalid calendar day {on!r}.") from None
        if scale not in CALENDAR_SCALES:
            raise ToolError(f"Unknown calendar scale {scale!r}.")

        self.calendar_scale("month")
        distance = self._calendar_month_distance(target)
        direction = "next" if distance > 0 else "previous"
        while distance:
            self.calendar_move(direction)
            remaining = self._calendar_month_distance(target)
            if abs(remaining) >= abs(distance):
                raise ToolError(f"The month grid did not advance toward {target}.", o.diagnose())
            distance = remaining

        picker = self._view_one(".o_datetime_picker", "calendar sidebar date picker", self._calendar_sidebar())
        days = o.visible(".o_date_item_cell:not(.o_out_of_range, [disabled])", picker, timeout=0)
        matches = [cell for cell in days if (label := norm(cell.inner_text())).isdecimal() and int(label) == target.day]
        if len(matches) != 1:
            raise ToolError(f"Expected one sidebar day for {target}, found {len(matches)}.", o.diagnose())
        o.shot(f"Focus calendar day {target}", matches)
        o._click_target(matches[0])
        o.settle()
        self.calendar_scale(scale)
        if not self._calendar_date_cells(target, scale):
            raise ToolError(f"The {scale} calendar does not show {target}.", o.diagnose())
        return self.calendar_period()
