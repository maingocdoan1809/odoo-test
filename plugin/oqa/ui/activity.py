"""Odoo's native chatter activity workflows and activity grid."""
from .errors import ToolError, norm

CHATTER = ".o-mail-Chatter"
ITEM = ".o-mail-Activity"
LABEL = ".o-mail-Activity-info .text-break"
SCHEDULE = "button[name='action_schedule_activities']"
DONE = ".o-mail-ActivityMarkAsDone"


class Activity:
    def __init__(self, o):
        self.o = o

    def _one(self, selector, root, target, *, timeout=2):
        o = self.o
        items = o.visible(selector, root, timeout=timeout)
        if len(items) != 1:
            raise ToolError(f"Expected one {target}, found {len(items)}.", o.diagnose())
        return items[0]

    def _chatter(self):
        return self._one(CHATTER, self.o.scope(), "active chatter panel")

    def _matches(self, summary):
        expected = norm(summary)
        return [item for item in self.o.visible(ITEM, self._chatter(), timeout=0)
                if norm(item.locator(LABEL).inner_text()).strip('“”"') == expected]

    def _item(self, summary):
        matches = self._matches(summary)
        if len(matches) != 1:
            raise ToolError(f"Expected one pending activity named {summary!r}, found {len(matches)}.", self.o.diagnose())
        return matches[0]

    def pending(self):
        """Read summaries of currently displayed pending chatter activities."""
        root = self._chatter()
        return [norm(text).strip('“”"') for text in root.locator(f"{ITEM} {LABEL}:visible").all_inner_texts()]

    def _click(self, target, caption):
        o = self.o
        if not target.is_enabled():
            raise ToolError(f"{caption} is disabled.", o.diagnose())
        o.shot(caption, [target])
        o._click_target(target)
        o.settle()

    def open_schedule(self):
        """Open the schedule wizard on the current chatter record."""
        self._click(self._one(".o-mail-Chatter-activity", self._chatter(), "Activity button"), "Schedule activity")
        self._wizard()

    def _wizard(self):
        o = self.o
        return self._one(".modal:not(.o_inactive_modal) .modal-content:has(.o_field_widget[name='date_deadline'])",
                         o.page, "active activity editor", timeout=4)

    def _date(self, due):
        if due is not None:
            o = self.o
            widget = self._one(".o_field_widget[name='date_deadline']:not(.o_readonly_modifier)", self._wizard(), "editable due date")
            o.form._date(widget, due, "date")
            o.settle()

    def _save(self):
        root = self._wizard()
        controls = self.o.visible(SCHEDULE, root, timeout=0)
        button = controls[0] if len(controls) == 1 else self._one(".modal-footer .btn-primary", root, "activity Save button")
        handle = root.element_handle()
        self._click(button, "Save activity")
        handle.wait_for_element_state("hidden", timeout=5000)

    def schedule(self, summary, *, due=None, activity_type=None, assignee=None, note=None):
        """Schedule an activity through the native wizard."""
        o = self.o
        self.open_schedule()
        if activity_type:
            o.form.set(activity_type_id=activity_type)
        if assignee is not None:
            wizard = self._wizard()
            field = "activity_user_id" if o.visible(
                ".o_field_widget[name='activity_user_id']", wizard, timeout=0
            ) else "user_id"
            o.form.set(**{field: assignee})
        o.form.set(summary=summary)
        if note is not None:
            o.form.set(note=note)
        self._date(due)
        self._save()

    def reschedule(self, summary, due, *, new_summary=None):
        """Edit one pending activity and save its new deadline."""
        item = self._item(summary)
        self._click(self._one(".o-mail-Activity-edit", item, "activity Edit control"), f"Edit activity {summary}")
        if new_summary is not None:
            self.o.form.set(summary=new_summary)
        self._date(due)
        self._save()

    def details(self, summary):
        """Reveal and read the activity's displayed type, assignee and deadline."""
        o = self.o
        item = self._item(summary)
        if not o.visible(".o-mail-Activity-details", item, timeout=0):
            self._click(self._one("button:has(.fa-info-circle)", item, "activity details toggle"), f"Activity details {summary}")
        table = self._one(".o-mail-Activity-details", item, "activity details")
        return [norm(row.inner_text()) for row in o.visible("tr", table, timeout=0)]

    def mark_done(self, summary, *, feedback=None):
        """Mark the uniquely identified pending activity as done."""
        o = self.o
        item = self._item(summary)
        self._click(self._one(".o-mail-Activity-markDone", item, "Mark Done control"), f"Mark done {summary}")
        popup = self._one(DONE, o.page, "completion popover")
        if feedback is not None:
            self._one("textarea", popup, "completion feedback").fill(str(feedback), timeout=3000)
        done = o.visible('button[aria-label="Done"]', popup, timeout=0)
        if len(done) != 1:
            raise ToolError("This activity requires the next activity to be scheduled.", o.diagnose())
        self._click(done[0], f"Complete activity {summary}")
        if self._matches(summary):
            raise ToolError(f"Activity {summary!r} is still pending.", o.diagnose())

    def _grid(self):
        return self._one(".o_activity_view .o_activity_view_table", self.o.scope(), "activity grid")

    def grid_types(self):
        """Read the activity type headings visible in the grid."""
        return [norm(t) for t in self._grid().locator("thead .o_activity_type_cell > div:first-child > span:first-child:visible").all_inner_texts()]

    def _grid_cell(self, record, activity_type):
        o = self.o
        types = self.grid_types()
        indexes = [index for index, title in enumerate(types) if title == norm(activity_type)]
        rows = [row for row in o.visible("tbody .o_data_row", self._grid(), timeout=0)
                if norm(record) and norm(record).casefold() in norm(row.locator("td:first-child").inner_text()).casefold()]
        if len(rows) != 1 or len(indexes) != 1:
            raise ToolError(f"Activity grid {record!r} / {activity_type!r}: {len(rows)} rows and {len(indexes)} columns.",
                            o.diagnose())
        cells = rows[0].locator(".o_activity_summary_cell")
        if cells.count() != len(types):
            raise ToolError("The displayed activity columns do not align with their headings.", o.diagnose())
        return cells.nth(indexes[0])

    def grid_open(self, record, activity_type):
        """Open the activity details or scheduler from the chosen grid cell."""
        cell = self._grid_cell(record, activity_type)
        controls = self.o.visible("button, [role=button]", cell, timeout=0)
        if len(controls) > 1:
            raise ToolError("The activity cell has multiple actionable controls.", self.o.diagnose())
        self._click(controls[0] if controls else cell, f"Activity grid {record} / {activity_type}")
