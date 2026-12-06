"""Browse nodes in the standard Odoo Hierarchy view."""
from .errors import ToolError, norm
from .js import TOP_LEVEL

VIEW = f".o_hierarchy_view{TOP_LEVEL}"
NODE = ".o_hierarchy_node_container"
CONTENT = ".o_hierarchy_node_content"


class Hierarchy:
    def _hierarchy_view(self):
        return self._view_one(VIEW, "main Hierarchy view")

    def hierarchy_nodes(self):
        """Read labels of the nodes rendered in the active hierarchy."""
        return [norm(text) for text in self._hierarchy_view().locator(f"{CONTENT}:visible").all_inner_texts()]

    def _hierarchy_matches(self, text):
        wanted = norm(text).casefold()
        return [node for node in self.o.visible(NODE, self._hierarchy_view(), timeout=0)
                if wanted and wanted in norm(node.locator(CONTENT).inner_text()).casefold()]

    def _hierarchy_node(self, text):
        matches = self._hierarchy_matches(text)
        if len(matches) != 1:
            raise ToolError(f"Expected one hierarchy node matching {text!r}, found {len(matches)}.", self.o.diagnose())
        return matches[0]

    def _hierarchy_click(self, target, caption):
        self.o.shot(caption, [target])
        self.o._click_target(target)
        self.o.settle()

    def hierarchy_expand(self, text, *, expanded=True):
        """Expand or fold a uniquely identified node's children."""
        node = self._hierarchy_node(text)
        selector = 'button[name="hierarchy_search_subsidiaries"]'
        button = self._view_one(selector, "hierarchy expand/fold button", node)
        current = "btn-secondary" in (button.get_attribute("class") or "").split()
        if current != expanded:
            self._hierarchy_click(button, f"{'Expand' if expanded else 'Fold'} hierarchy node {text}")
            state = "btn-secondary" if expanded else "btn-primary"
            self._view_one(f"{selector}.{state}", "updated hierarchy child state", self._hierarchy_node(text))

    def hierarchy_parent(self, text):
        """Reveal the currently available parent of a hierarchy node."""
        node = self._hierarchy_node(text)
        parent = self._view_one('button[name="hierarchy_search_parent_node"]', "hierarchy parent button", node)
        self._hierarchy_click(parent, f"Reveal parent of {text}")

    def hierarchy_open(self, text):
        """Open a record from its visible hierarchy card."""
        node = self._hierarchy_node(text)
        target = self._view_one(CONTENT, "hierarchy card content", node)
        self._hierarchy_click(target, f"Open hierarchy record {text}")
        self.o._wait_view(".o_form_view")
