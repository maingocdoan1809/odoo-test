"""Checks of a whole list or menu that a person would otherwise do by eye: which columns, in what order, which choices, how many records."""
import re

from .errors import ExpectFailed, ToolError, _num, norm
from .js import RECORDS, TOP_LEVEL

LIST_HEADERS = f".o_list_view{TOP_LEVEL} thead th[data-name]{TOP_LEVEL}"


def _in_order(values):
    """Ascending as numbers when every value is one, else as text. Databases differ on punctuation, so an order that ignores it counts too."""
    numbers = [_num(v) for v in values]
    if all(n is not None for n in numbers):
        return numbers == sorted(numbers)
    texts = [v.casefold() for v in values]
    bare = [re.sub(r"[\W_]+", "", t) for t in texts]
    return values == sorted(values) or texts == sorted(texts) or bare == sorted(bare)


class ListChecks:
    """Mixed into Odoo."""

    def _headers(self):
        found = [h for h in self.visible(LIST_HEADERS, self.scope(), timeout=2) if h.get_attribute("data-name")]
        if not found:
            raise ToolError("No list with columns is open.", self.diagnose())
        return found

    def _judge(self, kind, wanted, actual, right, targets):
        if not right:
            self.shot(f"{kind}: expected {wanted}, got {actual}"[:200], targets, ok=False)
            raise ExpectFailed(f"{kind}: expected {wanted}, the screen shows {actual}", wanted, actual)
        self._check(kind, f"{kind}: {actual}"[:200], targets, expected=wanted if isinstance(wanted, str) else None)
        return actual

    def expect_columns(self, labels):
        """The list shows exactly these column titles, in this order."""
        headers = self._headers()
        actual = [norm(h.inner_text()) for h in headers]
        return self._judge("columns", labels, actual, actual == [norm(label) for label in labels], headers)

    def expect_sorted(self, field, direction="ascending"):
        """The values of a column on this page really are in order (not only the arrow in its title)."""
        names = [h.get_attribute("data-name") for h in self._headers()]
        if field not in names:
            raise ToolError(f"No visible column {field!r}. Visible columns: {names}", self.diagnose())
        cells = [row.locator(f"td[name='{field}']").first for row in self.visible(RECORDS, self.scope(), timeout=2)]
        values = [norm(cell.inner_text()) for cell in cells]
        if len(set(values)) < 2:
            raise ToolError(f"Column {field!r} shows {len(set(values))} different value(s) on this page, so its order cannot be checked. Prepare records that differ.",
                            self.diagnose())
        ordered = values if direction == "ascending" else values[::-1]
        return self._judge(f"sorted {direction} by {field}", direction, values[:20], _in_order(ordered), cells[:1])

    def expect_choices(self, source, contains, unique=True):
        """The entries offered by a picker: `filter` (custom filter), `group` (custom group) or `export` (fields to export)."""
        read = {"filter": self.list.filter_fields, "group": self.list.group_fields, "export": lambda: self.export_fields()["available"]}
        actual = read[source]()
        missing = [label for label in contains if norm(label) not in actual]
        twice = sorted({label for label in actual if actual.count(label) > 1}) if unique else []
        wanted = {"contains": contains, **({"unique": True} if unique else {})}
        return self._judge(f"choices of {source}", wanted, actual if not twice else {"twice": twice, "all": actual}, not missing and not twice, [])

    def read_count(self):
        """How many records the open list has in total, for a later command."""
        self.settle()
        return self.list.page_range(exact=True)[2]
