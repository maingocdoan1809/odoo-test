"""Take the browser back to where a step started, so a repaired step runs on the records earlier steps made.

Only used when the failed step had saved nothing (run/script_units.can_resume decides). Unsaved edits are dropped
first: Odoo 17+ saves a dirty record when the page unloads, which would persist the failed attempt.
"""
import re
from urllib.parse import urlsplit


MODAL_CLOSE = ".modal:not(.o_inactive_modal) .modal-header .btn-close, .modal:not(.o_inactive_modal) .modal-footer .o_form_button_cancel"


def landing(url):
    """The page Odoo shows after login (home, or an app's own client action such as /odoo/discuss): it has no window-action
    view, so waiting for one fails. Odoo 17+ writes actions as /odoo/action-N, records as /odoo/<model>/<id>: both differ."""
    start = urlsplit(url)
    path = start.path.rstrip("/")
    app = re.fullmatch(r"/(?:odoo|web)/([a-z0-9_-]+)", path)
    return not start.fragment and (path in {"", "/web", "/odoo"} or bool(app and not app.group(1).startswith("action-")))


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
        if landing(url):
            o.model = o.action_xmlid = None
            o._wait_view(".o_main_navbar, .o_home_menu")
        else:
            o._wait_view()
    o.form.row = o.form.row_table = None
    return o.where()
