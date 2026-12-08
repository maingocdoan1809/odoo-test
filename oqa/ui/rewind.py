"""Take the browser back to where a step started, so a repaired step runs on the records earlier steps made.

Only used when the failed step had saved nothing (run/script_units.can_resume decides). Unsaved edits are dropped
first: Odoo 17+ saves a dirty record when the page unloads, which would persist the failed attempt.
"""
from urllib.parse import urlsplit


MODAL_CLOSE = ".modal:not(.o_inactive_modal) .modal-header .btn-close, .modal:not(.o_inactive_modal) .modal-footer .o_form_button_cancel"


def rewind(o, url):
    for _ in range(4):                                   # wizards and dialogs the failed step opened
        close = o.visible(MODAL_CLOSE, o.page, timeout=0)
        if not close:
            break
        close[-1].click()
        o.settle()
    o.form.discard()                                     # unsaved form edits, and Odoo's "discard changes?" question
    if url and o.page.url != url:
        o.page.goto(url, wait_until="domcontentloaded", timeout=30000)
        start = urlsplit(url)
        if start.path.rstrip("/") in {"", "/web", "/odoo"} and not start.fragment:
            o.model = o.action_xmlid = None
            o._wait_view(".o_main_navbar, .o_home_menu")
        else:
            o._wait_view()
    o.form.row = o.form.row_table = None
    return o.where()
