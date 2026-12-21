"""Wait for Odoo search facets and the rendered records to settle together."""

from playwright.sync_api import TimeoutError as BrowserTimeout

from . import js
from .errors import ToolError


_FINGERPRINT = """() => {
    const visible = el => el.getClientRects().length > 0;
    const scope = [...document.querySelectorAll('.modal:not(.o_inactive_modal) .modal-content')]
        .filter(visible).at(-1) || document;
    const selector = '.o_searchview_facet, .o_group_header, .o_data_row, .o_kanban_record, .o_pager_counter';
    return JSON.stringify([...scope.querySelectorAll(selector)].filter(visible).slice(0, 160)
        .map(el => [el.getAttribute('data-id'), (el.innerText || '').trim().slice(0, 200)]));
}"""


def fingerprint(o):
    evaluate = getattr(getattr(o, "page", None), "evaluate", None)
    return evaluate(_FINGERPRINT) if evaluate else None


def wait(o, before=None):
    matcher = getattr(getattr(o, "page", None), "wait_for_function", None)
    if matcher is None:
        o.settle()
        return
    expression = f"""before => {{
        const signature = ({_FINGERPRINT})();
        const quiet = ({js.QUIET})();
        const now = performance.now();
        const state = window.__oqaSearchStable ||= {{seen: null, since: now}};
        if (!quiet || signature !== state.seen) {{
            state.seen = signature;
            state.since = now;
            return false;
        }}
        return (typeof before !== 'string' || signature !== before) && now - state.since >= 120;
    }}"""
    try:
        matcher(expression, arg=before if isinstance(before, str) else None, timeout=3500, polling=50)
    except BrowserTimeout as exc:
        raise ToolError("Odoo search results did not stabilize after changing the filter.", o.diagnose()) from exc
    o.settle()
