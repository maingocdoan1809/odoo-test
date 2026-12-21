"""Where the browser is: the model, record, view and title Odoo's own action service shows (Form.from_action in Odoo tests).

Buttons, wizards and smart buttons open other records: after "Create Draft" the invoice is on screen, not the order.
Each command and each check records this location, so a check on the wrong record is visible to the agent and the user.
"""
from .navigation import active_record_id

WHERE_JS = """() => {
  const out = {};
  try {
    const controller = odoo.__WOWL_DEBUG__.root.env.services.action.currentController;
    if (controller) {
      const action = controller.action || {};
      const props = controller.props || {};
      out.action = action.xml_id || action.id || null;
      out.model = action.res_model || props.resModel || null;
      out.id = props.resId || null;
      out.view = (controller.view && controller.view.type) || props.type || null;
      out.title = controller.displayName || action.name || null;
    }
  } catch (error) {}
  const visible = el => !!(el && el.getClientRects().length);
  const crumbs = [...document.querySelectorAll('.o_breadcrumb .breadcrumb-item, .o_breadcrumb .active, .o_last_breadcrumb_item')]
    .filter(visible).map(el => el.textContent.replace(/\\s+/g, ' ').trim()).filter(Boolean);
  if (crumbs.length) out.title = crumbs[crumbs.length - 1];
  const modals = [...document.querySelectorAll('.modal:not(.o_inactive_modal) .modal-content')].filter(visible);
  if (modals.length) {
    const title = modals[modals.length - 1].querySelector('.modal-title');
    out.dialog = title ? title.textContent.replace(/\\s+/g, ' ').trim() : 'dialog';
  }
  return out;
}"""


def where(o):
    """{model, id, view, title, dialog}. Keeps o.model in step with the screen when Odoo's action service tells it."""
    try:
        raw = o.page.evaluate(WHERE_JS) or {}
    except Exception:
        raw = {}
    if raw.get("model") and not raw.get("dialog"):
        o.model = raw["model"]
    try:
        record = active_record_id(o.page.url)
    except Exception:
        record = None
    location = {"model": raw.get("model") or o.model, "id": record or raw.get("id"), "view": raw.get("view"),
                "title": raw.get("title"), "dialog": raw.get("dialog")}
    return {key: value for key, value in location.items() if value not in (None, "")}


def describe(location):
    """'account.move #57 form "Draft Invoice (S00153)"' plus the open dialog, or '' when nothing is known."""
    if not location or not location.get("model"):
        return ""
    text = location["model"] + (f" #{location['id']}" if location.get("id") else "")
    if location.get("view"):
        text += f" {location['view']}"
    if location.get("title"):
        text += f" {location['title']!r}"
    if location.get("dialog"):
        text += f", dialog {location['dialog']!r} open"
    return text
