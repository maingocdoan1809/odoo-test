"""The view pack: what the judges look at, captured by the tool the moment a case ends, while the browser still shows that screen.

For each role (author, verifier) the pack holds a picture of the page with a one-time stamp drawn on it by the tool, and one list of
the elements visible on the page, numbered #1, #2 ... with their place, text, icon classes and computed style. A judge points at
`#N` instead of guessing a CSS selector, and the tool measures what it points at. The stamp is kept only as a hash: an answer that
carries it proves the picture was opened.
"""
import hashlib
import json
import re
import secrets
from pathlib import Path

from .. import paths

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"       # no 0/O, 1/I/L: the stamp is read by eye
ROLES = ("author", "verifier")
MAX_ELEMENTS = 400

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

STAMP_ON_JS = r"""(code) => { const d = document.createElement('div'); d.id = '__oqa_stamp'; d.textContent = code;
  d.style.cssText = 'position:fixed;right:8px;bottom:8px;z-index:2147483647;font:700 26px/1 monospace;padding:6px 12px;background:#000;color:#ff0;letter-spacing:4px';
  document.body.appendChild(d); }"""
STAMP_OFF_JS = "() => { const d = document.getElementById('__oqa_stamp'); if (d) d.remove(); }"


def stamp_hash(code, salt):
    return hashlib.sha256(f"{salt}:{code}".encode()).hexdigest()


def new_code():
    return "".join(secrets.choice(ALPHABET) for _ in range(6))


def norm(text):
    return re.sub(r"[\s\u3000]+", "", str(text or "")).casefold()


def split_claims(text):
    """One approved sentence often carries several conditions. A judge answers each separately: cut at ; 。 newlines and '. '."""
    parts = re.split(r"[;；。\n]+|(?<=[.!?])\s+(?=[A-ZÀ-Ỹ\u3040-\u30ff\u4e00-\u9fff\[])", str(text or ""))
    return [p.strip(" -•\t") for p in parts if len(p.strip(" -•\t")) >= 3]


def claims_for(case, res):
    """The claims a judge answers: the approved text of every step (the quote of its oracle; else the analysis points), cut into single
    conditions, each with the framed pictures the run took in that step. Without analysis: the testcase's expected text."""
    analysis, steps = case.get("analysis") or {}, {s.get("n"): s for s in (res or {}).get("steps") or []}
    claims = []
    for step in analysis.get("steps") or []:
        n = step.get("n")
        oracle = step.get("oracle") or {}
        # The approved text itself (the verified quote of the testcase or BD), not the analysis' paraphrase of it: a paraphrase such as
        # "use image7 to check the order" cannot be judged on a screen.
        texts = split_claims(oracle.get("quote")) or [t for p in step.get("points") or [] for t in split_claims(p)] or split_claims(step.get("expected"))
        shots, seen_paths = [], set()
        for e in (steps.get(n) or {}).get("evidence") or []:
            path = e.get("path")
            if not path or path in seen_paths or e.get("phase") == "before":
                continue
            if e.get("framed") or e.get("ok") is False:
                seen_paths.add(path)
                shots.append({"path": path, "caption": e.get("caption", ""), "at": e.get("at", "")})
                if len(shots) >= 6:
                    break
        for k, t in enumerate(texts, 1):
            claims.append({"id": f"S{n}.{k}", "step": n, "text": t[:600], "evidence": shots, "source": oracle.get("ref") or ""})
    if not claims:
        raw = case.get("raw") or {}
        for k, t in enumerate(split_claims(raw.get("expected")) or [str(raw.get("title") or case.get("id") or "case")], 1):
            claims.append({"id": f"S1.{k}", "step": 1, "text": t[:600], "evidence": [], "source": ""})
    return claims


def capture(page, folder):
    """Take the pack from the page as it is now. Returns the pack dict (stamps hashed); raises when the page cannot be read."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    data = page.evaluate(ELEMENTS_JS, MAX_ELEMENTS)
    salt = secrets.token_hex(8)
    roles = {}
    for role in ROLES:
        code = new_code()
        image = folder / f"view_{role}.png"
        page.evaluate(STAMP_ON_JS, code)
        try:
            page.screenshot(path=str(image))
        finally:
            page.evaluate(STAMP_OFF_JS)
        roles[role] = {"image": str(image), "image_sha256": hashlib.sha256(image.read_bytes()).hexdigest(), "stamp_sha256": stamp_hash(code, salt)}
    pack = {"salt": salt, "roles": roles, "url": data["url"], "viewport": data["viewport"], "elements": data["elements"], "text": data["text"]}
    paths.write_json(folder / "elements.json", {"url": data["url"], "elements": data["elements"], "text": data["text"]})
    return pack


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
