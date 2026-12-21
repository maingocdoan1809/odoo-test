"""Live DOM for the AI that writes or repairs a script: what the screen really offers, region by region, in Odoo's own terms.

`o.inspect()` (in a script) and `oqa inspect` (no script) report, for the region on top (the open dialog, else the page):
fields with widget kind, required/editable state and value; buttons, links, tabs and menu items; list columns; dialogs; notifications.
`html=True` adds the raw HTML of the region. Failures of o.* commands attach the same snapshot (see gap.enrich), so a repair starts
from what the screen had, not from a guess. For investigation: a finished script should not contain it (lint warns)."""
from .errors import ToolError

_JS = r"""([root, html, limit]) => {
  const box = root || document;
  const vis = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
  const text = e => (e.getAttribute('aria-label') || e.getAttribute('title') || e.getAttribute('placeholder') || e.innerText || e.value || '')
                      .trim().replace(/\s+/g, ' ').slice(0, 70);
  const kind = e => ([...e.classList].find(c => /^o_field_(?!widget)/.test(c)) || '').replace('o_field_', '');
  const out = {fields: [], buttons: [], tabs: [], columns: [], dialogs: [], notifications: []};
  const seen = new Set();
  for (const e of box.querySelectorAll('.o_field_widget[name], [name].o_field_widget')) {
    if (!vis(e)) continue;
    const name = e.getAttribute('name');
    const input = e.querySelector('input, select, textarea');
    const readonly = e.classList.contains('o_readonly_modifier') || (input && (input.readOnly || input.disabled)) || !input && !e.querySelector('[contenteditable]');
    const key = name + '|' + (readonly ? 'r' : 'e') + '|' + kind(e);
    if (seen.has(key)) continue;
    seen.add(key);
    out.fields.push({name, kind: kind(e), editable: !readonly, required: e.classList.contains('o_required_modifier'),
                     invalid: e.classList.contains('o_field_invalid'), value: input ? (input.value || '').slice(0, 60) : text(e),
                     control: input ? input.tagName.toLowerCase() + (input.getAttribute('role') ? '[' + input.getAttribute('role') + ']' : '') : ''});
  }
  for (const e of box.querySelectorAll('button, a[role=button], .o_field_x2many_list_row_add > a, .dropdown-item, [role=menuitem]')) {
    if (!vis(e)) continue;
    const label = text(e);
    if (!label && !e.getAttribute('name')) continue;
    out.buttons.push({tag: e.tagName.toLowerCase(), label, name: e.getAttribute('name') || '', enabled: !e.disabled,
                      cls: [...e.classList].filter(c => /^(o_|btn-)/.test(c)).slice(0, 3).join(' ')});
    if (out.buttons.length >= limit) break;
  }
  for (const e of box.querySelectorAll('[role=tab], .nav-link')) if (vis(e)) out.tabs.push({label: text(e), active: e.classList.contains('active'), name: e.getAttribute('name') || ''});
  for (const e of box.querySelectorAll('th[data-name]')) if (vis(e)) out.columns.push({name: e.getAttribute('data-name'), label: text(e)});
  for (const m of document.querySelectorAll('.modal:not(.o_inactive_modal) .modal-content')) if (vis(m))
    out.dialogs.push({title: ((m.querySelector('.modal-title') || {}).innerText || '').trim(), buttons: [...m.querySelectorAll('.modal-footer button')].map(text)});
  for (const n of document.querySelectorAll('.o_notification')) if (vis(n)) out.notifications.push(text(n));
  if (html) out.html = (box.outerHTML || '').replace(/\s+/g, ' ').slice(0, html);
  return out;
}"""


def snapshot(o, within=None, selector=None, html=0, limit=60):
    """Structured DOM of one region. within: "page", a dialog title or a tab/section text; selector: a CSS region (investigation only)."""
    page = o.page
    if selector:
        scope = page.locator(selector).first
    elif within == "page":
        scope = None
    elif within:
        scope = next((s for s in (page.locator(".modal-content").filter(has_text=within), page.get_by_role("tab", name=within),
                                  page.locator(".o_notebook, .o_form_sheet, .o_list_renderer, .o_control_panel").filter(has_text=within))
                      if s.count()), None)
        if scope is None:
            raise ToolError(f"o.inspect(within={within!r}): no dialog, tab or block with that text is visible.", o.diagnose())
        scope = scope.last
    else:
        modals = page.locator(".modal:not(.o_inactive_modal) .modal-content")
        scope = modals.last if modals.count() else None
    handle = scope.element_handle() if scope is not None else None
    data = page.evaluate(_JS, [handle, int(html), int(limit)])
    data["url"] = page.url
    return data


def render(data):
    """Compact text for a person or an AI to read."""
    lines = [f"URL {data.get('url', '')}"]
    for d in data.get("dialogs", []):
        lines.append(f"dialog {d['title']!r} buttons={d['buttons']}")
    lines += [f"notification {n!r}" for n in data.get("notifications", [])]
    lines += [f"tab {t['label']!r}{' [active]' if t['active'] else ''}" for t in data.get("tabs", [])]
    for f in data.get("fields", []):
        lines.append(f"field {f['name']} kind={f['kind'] or '-'} {'editable' if f['editable'] else 'readonly'}"
                     f"{' required' if f['required'] else ''}{' INVALID' if f['invalid'] else ''} control={f['control'] or '-'} value={f['value']!r}")
    lines += [f"column {c['name']} {c['label']!r}" for c in data.get("columns", [])]
    lines += [f"button {b['label']!r}" + (f" name={b['name']}" if b['name'] else "") + ("" if b['enabled'] else " [disabled]") + f" <{b['tag']} {b['cls']}>"
              for b in data.get("buttons", [])]
    if data.get("html"):
        lines.append("html " + data["html"])
    return "\n".join(lines)


class Inspect:
    """`o.inspect(within=None, selector=None, html=0)`: print and return the live DOM of the region on top."""

    def __init__(self, o):
        self.o = o

    def __call__(self, within=None, selector=None, html=0, limit=60, show=True):
        data = snapshot(self.o, within=within, selector=selector, html=html, limit=limit)
        self.o.log["observed"].append("INSPECT " + data.get("url", ""))
        if show:
            print(render(data))
        return data
