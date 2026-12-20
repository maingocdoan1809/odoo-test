"""Short-lived references to concrete nodes in the active Odoo surface."""

from collections import Counter
from contextlib import suppress
from uuid import uuid4

from playwright.sync_api import Error as BrowserError

from .errors import ToolError


ACTIVE = """() => {
    const visible = el => !!el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
    return [...document.querySelectorAll('.modal:not(.o_inactive_modal) .modal-content')]
        .filter(visible).at(-1) || document.body;
}"""
DESCRIBE = r"""(node) => {
    const norm = value => (value || '').replace(/\s+/g, ' ').trim();
    const row = node.closest('.o_data_row, .o_kanban_record');
    const get = key => node.getAttribute(key) || '';
    return {
        name: get('name'), label: norm(get('aria-label') || get('title') ||
            (node.matches('input,textarea,select') ? '' : node.innerText)),
        role: get('role') || node.tagName.toLowerCase(),
        field: node.closest('.o_field_widget')?.getAttribute('name') || '',
        xmlid: get('data-menu-xmlid'), rowText: norm(row?.innerText),
        identity: [get('id'), get('href'), get('type'), get('data-id'), get('data-res-id'),
                   row?.getAttribute('data-id') || '', row?.getAttribute('data-res-id') || ''],
        clickable: node.matches('button,a,[role=button],[role=tab],[role=menuitem]'),
    };
}"""
TRACK = """root => {
    window.__oqaCliSnapshot?.observer.disconnect();
    const state = {root, changed: false};
    state.observer = new MutationObserver(() => state.changed = true);
    state.observer.observe(root, {childList: true, subtree: true, characterData: true,
        attributes: true, attributeFilter: ['name', 'role', 'href', 'aria-label', 'title', 'data-id',
        'data-res-id', 'data-menu-xmlid', 'disabled', 'aria-disabled']});
    window.__oqaCliSnapshot = state;
}"""
ACT = f"""(node, [root, original, click]) => {{
    const state = window.__oqaCliSnapshot;
    if (!state || state.root !== root || state.changed || state.observer.takeRecords().length ||
        !node.isConnected || node.ownerDocument !== document || !root.contains(node) ||
        ({ACTIVE})() !== root || !node.getClientRects().length || getComputedStyle(node).visibility === 'hidden' ||
        JSON.stringify(({DESCRIBE})(node)) !== JSON.stringify(original)) return 'stale';
    if (!click) return 'ok';
    if (node.matches(':disabled,[aria-disabled=true]') || node.closest('[inert]')) return 'disabled';
    node.click();
    return 'ok';
}}"""


class StaleRef(ToolError):
    code = "STALE_REF"


class Snapshot:
    def __init__(self, o):
        self.o = o
        self.instance = uuid4().hex
        self.generation = 0
        self._nodes = {}
        self._root = None
        self._page = None

    def clear(self):
        handles = [node for node, _ in self._nodes.values()]
        if self._root is not None:
            handles.append(self._root)
        for value in handles:
            with suppress(BrowserError):
                value.dispose()
        self._nodes.clear()
        self._root = None
        self._page = None

    def take(self, limit=60):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Snapshot limit must be between 1 and 100")
        self.clear()
        self.generation += 1
        self._page = page = self.o.page
        root = page.evaluate_handle(ACTIVE).as_element()
        if root is None:
            raise ToolError("No active Odoo surface.")
        self._root = root
        root.evaluate(TRACK)
        nodes = root.query_selector_all("button, a, [role=button], [role=tab], [role=menuitem], "
                                        ".o_field_widget[name], .o_data_row, .o_kanban_record")
        controls = []
        for node in nodes:
            if len(controls) >= limit or not node.is_visible():
                node.dispose()
                continue
            value = node.evaluate(DESCRIBE)
            ref = f"@{self.instance}.{self.generation}.{len(controls) + 1}"
            self._nodes[ref] = node, value
            controls.append({"ref": ref, **{key: text[:180] if isinstance(text, str) else text
                                           for key, text in value.items() if key != "identity" and text}})
        return {"generation": self.generation, "location": self.o.where(), "controls": controls}

    def _act(self, ref, click):
        entry = self._nodes.get(ref)
        if entry is None or self.o.page is not self._page:
            raise StaleRef("Reference is stale. Take a fresh snapshot.")
        node, descriptor = entry
        if click and not descriptor["clickable"]:
            raise ToolError("This reference is not a clickable control.")
        try:
            status = node.evaluate(ACT, [self._root, descriptor, click])
        except BrowserError as exc:
            # Evaluation can fail after a click that navigates. Never replay it.
            if click:
                raise ToolError("Odoo navigated or disconnected during the click.",
                                {"code": "WRITE_OUTCOME_UNKNOWN"}) from exc
            raise StaleRef("Reference is stale. Take a fresh snapshot.") from exc
        if status == "stale":
            raise StaleRef("Reference is stale. Take a fresh snapshot.")
        if status == "disabled":
            raise ToolError("This control is disabled.")
        return descriptor

    def semantic_click(self, ref):
        value = self._act(ref, False)
        if value["rowText"] or value["role"] not in {"button", "tab", "a"}:
            raise ToolError("Record this action using an explicit semantic row or dialog command.")
        for key in ("name", "label"):
            if value[key]:
                matches = Counter(item[key] for _, item in self._nodes.values() if item["clickable"])
                if matches[value[key]] == 1:
                    return {key: value[key]}
        raise ToolError("Choose a unique technical name or label before recording this action.")

    def click(self, ref):
        self._act(ref, False)
        self._act(ref, True)
        self.clear()
        self.o.settle()
