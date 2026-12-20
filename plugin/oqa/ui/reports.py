"""UI operations on standard Odoo Pivot and Graph reports."""
import re
from contextlib import contextmanager

from .downloads import capture_download
from .errors import ToolError, norm
from .js import RECORD_VIEWS

PIVOT = ".o_pivot table"
GRAPH = ".o_graph_renderer"
TOOLTIP = ".o_graph_custom_tooltip"
GROUP_HEADER = ".o_pivot_header_cell_opened, .o_pivot_header_cell_closed"
PIVOT_MENU = ".o-dropdown--menu:has(.o_menu_item, select.o_add_custom_group_menu)"
GRAPH_OPTION = {"stacked": ".o_graph_button.fa-database", "cumulative": ".o_graph_button.fa-signal"}
GRAPH_SORT = {"ascending": ".o_graph_button.fa-sort-amount-asc", "descending": ".o_graph_button.fa-sort-amount-desc"}
PERCENTAGE = re.compile(r"\s*\(([\d.,\s]+)\s*%\)\s*$")

PIVOT_LAYOUT = """table => {
    const columns = [];
    for (const [rowIndex, row] of [...table.tHead.rows].entries()) {
        let position = 0;
        for (const [cellIndex, cell] of [...row.cells].entries()) {
            while (columns[position]?.some(c => c.until >= rowIndex)) position++;
            const entry = {
                label: cell.querySelector('span')?.innerText.trim() ?? cell.innerText.trim(),
                until: rowIndex + cell.rowSpan - 1, rowIndex, cellIndex,
                measure: cell.classList.contains('o_pivot_measure_row'),
                expanded: cell.matches('.o_pivot_header_cell_opened') ? true :
                          cell.matches('.o_pivot_header_cell_closed') ? false : null,
            };
            for (let i = position; i < position + cell.colSpan; i++) {
                (columns[i] ||= []).push(entry);
            }
            position += cell.colSpan;
        }
    }
    const headers = new Map();
    const measures = columns.map(path => {
        const groups = [];
        for (const cell of path.filter(cell => cell.expanded !== null)) {
            groups.push(cell.label);
            headers.set(cell, {...cell, path: [...groups]});
        }
        return {header: path.find(cell => cell.measure), path: groups};
    });
    const parents = [];
    const rows = [...table.tBodies[0].rows].map((row, rowIndex) => {
        const th = row.cells[0];
        const style = getComputedStyle(th);
        const indent = Number.parseFloat(style.direction === 'rtl' ? style.paddingRight : style.paddingLeft);
        while (parents.length && parents.at(-1).indent >= indent) parents.pop();
        parents.push({label: th.querySelector('span').innerText.trim(), indent});
        return {rowIndex, path: parents.map(node => node.label),
                expanded: th.classList.contains('o_pivot_header_cell_opened')};
    });
    return {rows, columns: [...headers.values()], measures};
}"""

GRAPH_POINTS = """canvas => {
    const chart = window.Chart?.getChart(canvas);
    if (!chart || !chart.width || !chart.height) return [];
    return chart.data.datasets.flatMap((dataset, datasetIndex) => {
        if (!chart.isDatasetVisible(datasetIndex)) return [];
        return chart.getDatasetMeta(datasetIndex).data.flatMap((element, index) => {
            if (element.skip || element.hidden || !chart.getDataVisibility(index)) return [];
            const {x, y} = element.getCenterPoint();
            if (!Number.isFinite(x) || !Number.isFinite(y)) return [];
            return [{group: [chart.data.labels[index]].flat().join(' / '),
                     series: dataset.label || '', x: x / chart.width, y: y / chart.height}];
        });
    });
}"""

GRAPH_LEGEND = """canvas => {
    const chart = window.Chart?.getChart(canvas);
    const legend = chart?.legend;
    if (!legend?.legendItems || !legend?.legendHitBoxes || !chart.width || !chart.height) return [];
    return legend.legendItems.flatMap((item, index) => {
        const box = legend.legendHitBoxes[index];
        if (!box?.width || !box.height) return [];
        return [{label: item.fullText || item.text, visible: !item.hidden,
                 x: (box.left + box.width / 2) / chart.width, y: (box.top + box.height / 2) / chart.height}];
    });
}"""

def _path_matches(path, requested):
    parts = (requested,) if isinstance(requested, str) else (requested or ())
    wanted = [norm(part) for part in parts]
    return not wanted or [norm(part) for part in path][-len(wanted):] == wanted


class ReportViews:
    @contextmanager
    def _measure_menu(self):
        o = self.o
        selector = ".o_pivot_buttons [role=toolbar] button.btn-primary, .o_graph_renderer [role=toolbar] button.btn-primary"
        toggle = self._view_one(selector, "report Measures selector")
        if toggle.get_attribute("aria-expanded") != "true":
            o._click_target(toggle)
        try:
            menu = self._view_one(".o-dropdown--menu:has(.o_menu_item)", "report Measures menu", o.page)
            yield o.visible(".o_menu_item", menu, timeout=0)
        finally:
            if toggle.get_attribute("aria-expanded") == "true":
                o._click_target(toggle)

    def report_measures(self):
        """Read the displayed report measures and the active selections."""
        with self._measure_menu() as options:
            return [{"label": norm(option.inner_text()),
                     "enabled": "selected" in (option.get_attribute("class") or "").split()} for option in options]

    def measure(self, label, *, enabled=True):
        """Select a graph measure, or set an individual Pivot measure on or off."""
        o = self.o
        with self._measure_menu() as displayed:
            options = [option for option in displayed if norm(option.inner_text()) == norm(label)]
            if len(options) != 1:
                raise ToolError(f"Found {len(options)} report measures named {label!r}.", o.diagnose())
            selected = "selected" in (options[0].get_attribute("class") or "").split()
            if not enabled and o.visible(GRAPH, o.scope(), timeout=0):
                raise ToolError("A Graph view requires one selected measure.", o.diagnose())
            if selected != enabled:
                o.shot(f"Set measure {label}: {enabled}", options)
                o._click_target(options[0])
                o.settle()

    def _pivot_layout(self):
        table = self._view_one(PIVOT, "rendered pivot table")
        return table, table.evaluate(PIVOT_LAYOUT)

    @staticmethod
    def _pivot_column_header(table, entry):
        return table.locator("thead tr").nth(entry["rowIndex"]).locator("th").nth(entry["cellIndex"])

    def _pivot_measure(self, layout, measure, column):
        matches = [(index, cell["header"]) for index, cell in enumerate(layout["measures"])
                   if cell.get("header") and norm(cell["header"]["label"]) == norm(measure)
                   and _path_matches(cell["path"], column)]
        if len(matches) != 1:
            raise ToolError(f"Pivot measure {measure!r} in column {column!r} matched {len(matches)} columns.",
                            self.o.diagnose())
        return matches[0]

    def _pivot_cell(self, row, measure, column=None):
        table, layout = self._pivot_layout()
        index, _ = self._pivot_measure(layout, measure, column)
        rows = [node for node in layout["rows"] if _path_matches(node["path"], row)]
        if len(rows) != 1:
            raise ToolError(f"Pivot row {row!r} matched {len(rows)} rows.", self.o.diagnose())
        return table.locator("tbody tr").nth(rows[0]["rowIndex"]).locator("th, td").nth(index)

    def pivot_headers(self):
        """Read rendered row and column paths, with their expanded states and measures."""
        _, layout = self._pivot_layout()
        return {**{axis: [{"path": cell["path"], "expanded": cell["expanded"]} for cell in layout[axis]]
                   for axis in ("rows", "columns")},
                "measures": [{"path": cell["path"], "label": cell["header"]["label"]}
                             for cell in layout["measures"] if cell.get("header")]}

    def _pivot_header(self, axis, path):
        if axis not in {"row", "column"}:
            raise ToolError("Choose the row or column Pivot axis.")
        if not path:
            raise ToolError("Provide a visible Pivot header label or path.")
        table, layout = self._pivot_layout()
        entries = [cell for cell in layout[f"{axis}s"] if _path_matches(cell["path"], path)]
        if len(entries) != 1:
            raise ToolError(f"Pivot {axis} header {path!r} matched {len(entries)} headers.", self.o.diagnose())
        entry = entries[0]
        header = (table.locator(f"tbody tr > :is({GROUP_HEADER})").nth(entry["rowIndex"]) if axis == "row"
                  else self._pivot_column_header(table, entry))
        return header, entry["expanded"]

    def _report_click(self, button, label):
        o = self.o
        if not button.is_enabled():
            raise ToolError(f"{label} is disabled.", o.diagnose())
        o.shot(label, [button])
        o._click_target(button)
        o.settle()

    def pivot_group(self, axis, path, field, *, interval=None):
        """Choose a subgroup from a closed Pivot header, using its menu label or technical field."""
        o = self.o
        header, expanded = self._pivot_header(axis, path)
        if expanded:
            raise ToolError(f"Pivot header {path!r} already has an expanded group.", o.diagnose())
        self._report_click(header, f"Open grouping menu for {path}")
        menu = self._view_one(PIVOT_MENU, "Pivot grouping menu", o.page)
        options = [item for item in o.visible(".o_menu_item", menu, timeout=0)
                   if norm(item.inner_text()) == norm(field)]
        if len(options) == 1:
            self._report_click(options[0], f"Choose Pivot group {field}")
            if interval is not None:
                items = [item for item in o.visible(".o-dropdown--menu .o_item_option", o.page)
                         if norm(item.inner_text()) == norm(interval)]
                if len(items) != 1:
                    raise ToolError(f"No unique Pivot interval {interval!r} for {field!r}.", o.diagnose())
                self._report_click(items[0], f"Choose Pivot interval {interval}")
        elif not options and interval is None:
            select = self._view_one("select.o_add_custom_group_menu", "Pivot custom group selector", menu)
            fields = select.locator("option").evaluate_all("options => options.map(option => option.value)")
            if field not in fields:
                labels = menu.locator(".o_menu_item:visible").all_inner_texts()
                raise ToolError(f"Pivot group {field!r} is unavailable. Visible choices: {labels}.", o.diagnose())
            o.shot(f"Choose Pivot group {field}", [select])
            select.select_option(value=field, timeout=3000)
            o.settle()
        else:
            raise ToolError(f"No unique Pivot group {field!r}.", o.diagnose())

    def pivot_fold(self, axis, path):
        """Close the named group on one Pivot axis."""
        header, expanded = self._pivot_header(axis, path)
        if expanded:
            self._report_click(header, f"Fold Pivot {axis} {path}")

    def pivot_unfold(self, axis, path):
        """Reopen a folded group whose subgrouping Odoo still has configured."""
        header, expanded = self._pivot_header(axis, path)
        if expanded:
            return
        self._report_click(header, f"Unfold Pivot {axis} {path}")
        if not self._pivot_header(axis, path)[1]:
            o = self.o
            if o.visible(PIVOT_MENU, o.page, timeout=0):
                o.page.keyboard.press("Escape")
            raise ToolError(f"Choose a subgroup for Pivot {axis} {path!r} with pivot_group().", o.diagnose())

    def pivot_flip(self):
        """Swap the row and column axes using the native Pivot toolbar."""
        self._report_click(self._view_one(".o_pivot_buttons .o_pivot_flip_button", "Pivot flip button"),
                           "Flip Pivot axes")

    def pivot_expand_all(self):
        """Expand the configured groups on both Pivot axes."""
        self._report_click(self._view_one(".o_pivot_buttons .o_pivot_expand_button", "Pivot expand button"),
                           "Expand all Pivot groups")

    def pivot_download(self):
        """Download the active Pivot report as an XLSX through the browser."""
        button = self._view_one(".o_pivot_buttons .o_pivot_download:enabled", "Pivot XLSX download")
        return capture_download(self.o, button, "Download Pivot XLSX")

    def pivot_sort(self, measure, direction, *, column=None):
        """Sort Pivot rows by a rendered measure and optional column path."""
        orders = {"ascending": "asc", "descending": "desc"}
        if direction not in orders:
            raise ToolError("Use ascending or descending to sort Pivot rows.")
        desired = f"o_pivot_sort_order_{orders[direction]}"
        for _ in range(2):
            table, layout = self._pivot_layout()
            _, entry = self._pivot_measure(layout, measure, column)
            header = self._pivot_column_header(table, entry)
            if desired in (header.get_attribute("class") or "").split():
                return
            self._report_click(header, f"Sort Pivot by {measure} {direction}")
        table, layout = self._pivot_layout()
        _, entry = self._pivot_measure(layout, measure, column)
        if desired not in (self._pivot_column_header(table, entry).get_attribute("class") or "").split():
            raise ToolError(f"Pivot did not sort {direction} for {measure!r}.", self.o.diagnose())

    def pivot_value(self, row, measure, *, column=None):
        """Read the rendered value at the chosen pivot row and measure/column path."""
        return norm(self._pivot_cell(row, measure, column).inner_text())

    def pivot_open(self, row, measure, *, column=None):
        """Drill down from a clickable rendered Pivot cell to its source records."""
        o = self.o
        cell = self._pivot_cell(row, measure, column)
        if "cursor-pointer" not in (cell.get_attribute("class") or "").split():
            raise ToolError("The specified Pivot cell does not allow drill-down.", o.diagnose())
        o.shot(f"Pivot drill-down {row} / {measure}", [cell])
        o._click_target(cell)
        o._wait_view(RECORD_VIEWS)

    def graph_type(self, mode):
        """Select the Graph chart type via its native toolbar."""
        if mode not in {"bar", "line", "pie"}:
            raise ToolError(f"Invalid graph type {mode!r}.")
        graph = self._view_one(GRAPH, "graph renderer")
        button = self._view_one(f'.o_graph_button[data-mode="{mode}"]', "graph type button", graph)
        if "active" not in (button.get_attribute("class") or "").split():
            self._report_click(button, f"Show {mode} graph")

    def graph_option(self, option, *, enabled=True):
        """Set a chart's Stacked or Cumulative control when the mode supports it."""
        if option not in GRAPH_OPTION:
            raise ToolError(f"Unknown graph option {option!r}.")
        graph = self._view_one(GRAPH, "graph renderer")
        button = self._view_one(GRAPH_OPTION[option], f"graph {option} control", graph)
        active = "active" in (button.get_attribute("class") or "").split()
        if active != enabled:
            self._report_click(button, f"Set graph {option}: {enabled}")

    def graph_sort(self, direction):
        """Choose ascending or descending, or clear the current graph sort with None."""
        if direction is not None and direction not in GRAPH_SORT:
            raise ToolError("Use ascending, descending or None to sort the graph.")
        graph = self._view_one(GRAPH, "graph renderer")
        current = self.graph_settings()["sort"]
        if current != direction:
            selector = GRAPH_SORT[direction or current]
            self._report_click(self._view_one(selector, "graph sort control", graph), f"Graph sort {direction}")

    def graph_settings(self):
        """Read chart type, available toggles and active sort from the toolbar."""
        o = self.o
        graph = self._view_one(GRAPH, "graph renderer")
        mode = self._view_one(".o_graph_button[data-mode].active", "active graph mode", graph)
        options = {key: (bool(o.visible(f"{selector}.active", graph, timeout=0))
                         if o.visible(selector, graph, timeout=0) else None)
                   for key, selector in GRAPH_OPTION.items()}
        sort = next((key for key, selector in GRAPH_SORT.items()
                     if o.visible(f"{selector}.active", graph, timeout=0)), None)
        return {"mode": mode.get_attribute("data-mode"), "sort": sort, **options}

    def graph_load_all(self):
        """Load the rest of a sampled chart through its displayed link."""
        link = self._view_one(f"{GRAPH} .o_graph_load_all_btn", "graph Load everything link")
        self._report_click(link, "Load all graph data")

    def graph_legend(self):
        """Read the labels and visibility of the drawn legend entries."""
        canvas = self._view_one(f"{GRAPH} canvas", "rendered graph canvas")
        return [{key: item[key] for key in ("label", "visible")} for item in canvas.evaluate(GRAPH_LEGEND)]

    def graph_series(self, label, *, visible=True):
        """Toggle one rendered legend entry by its full label."""
        o = self.o
        canvas = self._view_one(f"{GRAPH} canvas", "rendered graph canvas")
        o.shot(f"Set graph legend {label}: {visible}", [canvas])
        items = [item for item in canvas.evaluate(GRAPH_LEGEND) if norm(item["label"]) == norm(label)]
        if len(items) != 1:
            raise ToolError(f"Graph legend {label!r} matched {len(items)} entries.", o.diagnose())
        if items[0]["visible"] != visible:
            box = canvas.bounding_box()
            if not box:
                raise ToolError("The graph legend has no visible click surface.", o.diagnose())
            o.page.mouse.click(box["x"] + items[0]["x"] * box["width"], box["y"] + items[0]["y"] * box["height"])
            o.settle()
            updated = [item["visible"] for item in canvas.evaluate(GRAPH_LEGEND)
                       if norm(item["label"]) == norm(label)]
            if updated != [visible]:
                raise ToolError(f"The graph legend did not change visibility for {label!r}.", o.diagnose())

    def _graph_target(self, group, series=None):
        o = self.o
        canvas = self._view_one(f"{GRAPH} canvas", "rendered graph canvas")
        points = [point for point in canvas.evaluate(GRAPH_POINTS) if norm(point["group"]) == norm(group)
                  and (series is None or norm(point["series"]) == norm(series))]
        if len(points) != 1:
            raise ToolError(f"Found {len(points)} rendered graph points for {group!r} / {series!r}.", o.diagnose())
        canvas.scroll_into_view_if_needed(timeout=3000)
        box = canvas.bounding_box()
        if not box:
            raise ToolError("The graph has no visible hover surface.", o.diagnose())
        return canvas, box["x"] + points[0]["x"] * box["width"], box["y"] + points[0]["y"] * box["height"]

    def _graph_point(self, group, series=None):
        o = self.o
        _, x, y = self._graph_target(group, series)
        o.page.mouse.move(x, y)
        tooltip = self._view_one(TOOLTIP, f"graph tooltip for {group!r}", o.page)
        rows = o.visible("tbody tr:has(.o_value)", tooltip, timeout=0)
        if series is not None and len(rows) > 1:
            rows = [row for row in rows if norm(series).casefold() in norm(row.locator(".o_label").inner_text()).casefold()]
        if len(rows) != 1:
            raise ToolError(f"Graph tooltip has {len(rows)} values for {group!r} / {series!r}.", o.diagnose())
        return rows[0].locator(".o_value"), tooltip

    def graph_points(self):
        """Discover the displayed graph groups and series, without reading measure values."""
        canvas = self._view_one(f"{GRAPH} canvas", "rendered graph canvas")
        return [{"group": norm(point["group"]), "series": norm(point["series"])} for point in canvas.evaluate(GRAPH_POINTS)]

    def graph_value(self, group, *, series=None):
        """Hover a rendered point and read the value from Odoo's visible tooltip."""
        cell, _ = self._graph_point(group, series)
        return norm(cell.inner_text())

    def _graph_value_and_share(self, cell):
        text = norm(cell.inner_text())
        share = PERCENTAGE.search(text)
        return (text[:share.start()].strip(), share[1]) if share else (text, None)

    def graph_open(self, group, *, series=None):
        """Click a rendered graph point to open its linked source records."""
        o = self.o
        if self.graph_settings()["mode"] == "line":
            raise ToolError("Odoo's line chart does not open source records from points.", o.diagnose())
        canvas = self._view_one(f"{GRAPH} canvas", "rendered graph canvas")
        o.shot(f"Graph drill-down {group}", [canvas])
        _, x, y = self._graph_target(group, series)
        o.page.mouse.click(x, y)
        o._wait_view(RECORD_VIEWS)
