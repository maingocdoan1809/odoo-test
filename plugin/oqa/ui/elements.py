"""Find, press and describe visible elements."""
import json

from .errors import ToolError


def only_visible(o, selector, root, description, *, timeout=1):
    """The one visible match of `selector` under `root`; ToolError when there is none or several."""
    items = o.visible(selector, root, timeout=timeout)
    if len(items) != 1:
        raise ToolError(f"Expected one {description}, found {len(items)}.", o.diagnose())
    return items[0]


def press_enabled(o, target, caption):
    """Picture, click and settle; ToolError when the control is disabled."""
    if not target.is_enabled():
        raise ToolError(f"{caption} is disabled.", o.diagnose())
    o.shot(caption, [target])
    o._click_target(target)
    o.settle()

ELEMENTS_JS = r"""(limit) => {
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && Number(s.opacity) !== 0; };
  const sel = 'button,a,input,select,textarea,label,th,td,li,h1,h2,h3,h4,h5,i,span,img,svg,[role],[name],.o_control_panel,.o_form_sheet,'
    + '.o_notebook,.o_list_renderer,.modal-content,.o_breadcrumb,.o_cp_buttons,.o_navbar,.dropdown-menu,.o_group,.o_inner_group,'
    + '.o_form_statusbar,.o_field_widget,.o_data_row,.o_kanban_record,.o_notification,.o_form_button_save,.o_form_button_cancel';
  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  const own = e => clean([...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(' '));
  const out = [], idOf = new Map();
  for (const e of document.querySelectorAll(sel)) {
    if (e.id === '__oqa_stamp' || e.closest('#__oqa_stamp') || !vis(e)) continue;
    const cls = [...e.classList];
    const icon = cls.filter(c => /^(fa|oi|o_icon)/.test(c)).concat(
      [...e.querySelectorAll('i,svg,img')].slice(0, 3).flatMap(i => [...i.classList].filter(c => /^(fa|oi|o_icon)/.test(c))));
    const interactive = /^(button|a|input|select|textarea)$/i.test(e.tagName) || e.getAttribute('role') || e.getAttribute('name');
    const landmark = cls.some(c => /^o_(control_panel|form_sheet|notebook|list_renderer|breadcrumb|cp_buttons|navbar|group|inner_group|form_statusbar|data_row|kanban_record|notification|form_button)/.test(c)) || cls.includes('modal-content');
    const text = clean(e.innerText || e.value || '').slice(0, 90);
    if (!(own(e) || interactive || landmark || icon.length)) continue;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    let p = e.parentElement; while (p && !idOf.has(p)) p = p.parentElement;
    const id = '#' + (out.length + 1);
    idOf.set(e, id);
    out.push({id, tag: e.tagName.toLowerCase(), x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
      text, cls: cls.filter(c => /^(o_|fa|oi|btn|nav|active|text-|bg-)/.test(c)).slice(0, 8).join(' '),
      name: e.getAttribute('name') || '', role: e.getAttribute('role') || '', label: e.getAttribute('aria-label') || e.getAttribute('title') || '',
      icon: [...new Set(icon)].slice(0, 4).join(' '), disabled: !!e.disabled, parent: p ? idOf.get(p) : '',
      style: {color: s.color, background: s.backgroundColor, border: s.borderTopWidth + ' ' + s.borderTopColor, radius: s.borderTopLeftRadius,
              weight: s.fontWeight, overflowY: s.overflowY, display: s.display}});
    if (out.length >= limit) break;
  }
  return {url: location.href, viewport: [innerWidth, innerHeight], elements: out, text: clean(document.body.innerText).slice(0, 6000)};
}"""


def element_line(e):
    box = f"[{e['x']},{e['y']} {e['w']}x{e['h']}]"
    bits = [e["id"], e["tag"] + ("." + e["cls"].split()[0] if e["cls"] else ""), box]
    if e["text"]:
        bits.append(json.dumps(e["text"][:60], ensure_ascii=False))
    if e["icon"]:
        bits.append("icon=" + e["icon"])
    if e["name"]:
        bits.append("name=" + e["name"])
    if e["label"]:
        bits.append("label=" + json.dumps(e["label"][:40], ensure_ascii=False))
    if e["disabled"]:
        bits.append("[disabled]")
    if e["parent"]:
        bits.append("in " + e["parent"])
    return " ".join(bits)
