"""Read and open group headers in the standard List view."""
import re

from .errors import ToolError, norm
from .js import TOP_LEVEL

GROUP_HEADERS = f".o_list_view{TOP_LEVEL} .o_group_header{TOP_LEVEL}"


class ListGroups:
    def _groups(self):
        o = self.o
        groups = []
        for header in o.visible(GROUP_HEADERS, o.scope(), timeout=0):
            label = header.locator(".o_group_name > div").evaluate(
                "el => [...el.childNodes].filter(n => n.nodeType === Node.TEXT_NODE).map(n => n.textContent).join(' ')")
            match = re.fullmatch(r"(.*?)\s*\(([\d.,\s]+)\)", norm(label))
            if match:
                groups.append((match[1], int(re.sub(r"\D", "", match[2])), header))
        if not groups:
            raise ToolError("No visible grouped-list headers with counts were found.", o.diagnose())
        return groups

    @staticmethod
    def _group_expanded(header):
        return "o_group_open" in (header.get_attribute("class") or "").split()

    def _group_path_rows(self):
        trail = []
        for name, count, header in self._groups():
            level = header.locator(".o_group_caret").evaluate(
                "caret => caret.style.getPropertyValue('--o-list-group-level').trim()")
            if not level or not level.isdecimal() or int(level) > len(trail):
                raise ToolError("The group header has no readable nesting level.", self.o.diagnose())
            trail[int(level):] = [name]
            yield tuple(trail), count, header

    def group_paths(self):
        """Read the path, count and fold state of every rendered list group."""
        return [{"path": list(path), "count": count, "expanded": self._group_expanded(header)}
                for path, count, header in self._group_path_rows()]

    def _group_path(self, names):
        matches = [(count, header) for path, count, header in self._group_path_rows() if path == names]
        if len(matches) != 1:
            raise ToolError(f"Found {len(matches)} visible list groups at {names!r}.", self.o.diagnose())
        return matches[0]

    def expand_group(self, label, *, expanded=True):
        """Toggle a single group name or an explicit path through parent groups."""
        if isinstance(label, (tuple, list)):
            names = tuple(norm(name) for name in label)
            if not names or "" in names:
                raise ToolError("A list group path requires one or more nonempty labels.")
            if expanded:
                for depth in range(1, len(names)):
                    _, parent = self._group_path(names[:depth])
                    self._set_group(parent, names[:depth], True)
            _, group = self._group_path(names)
        else:
            groups = [group for name, _, group in self._groups() if name == norm(label)]
            if len(groups) != 1:
                raise ToolError(f"Found {len(groups)} visible groups named {label!r}.", self.o.diagnose())
            group = groups[0]
        self._set_group(group, label, expanded)

    def _set_group(self, group, label, expanded):
        if self._group_expanded(group) != expanded:
            o = self.o
            o.shot(f"{'Expand' if expanded else 'Fold'} {label}", [group])
            o._click_target(group.locator(".o_group_name"))
            o.settle()
