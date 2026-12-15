"""Tool gaps: when no dedicated o.* method fits the screen, the run still has a way forward.

1. o.free('ui', why, op=..., name=..., ...) acts on what is visible by role, label, text or field name. No CSS, no ids.
   It picks the one interactive match when the screen shows the same name twice (readonly header + editable body),
   takes before/after shots, and says which candidates it saw when it cannot decide (pass nth= or within=).
2. enrich(session, exc, call, args) runs for any exception of any o.* command: it appends the controls on screen and a ready
   o.free('ui', ...) call to the message, and fills exc.diagnosis["fallback"], so a failure always names the next step.
"""
import difflib

from .errors import ToolError

UI_OPS = {"click", "dblclick", "hover", "fill", "type", "press", "select", "check", "uncheck", "text", "wait", "count"}
_WRITE_OPS = {"fill", "type", "select", "check", "uncheck"}
_ROLES = ("button", "link", "menuitem", "tab", "checkbox", "radio", "option", "switch", "combobox", "textbox")

_CONTROLS_JS = """(root) => {
  const box = root || document;
  const seen = [], out = [];
  const q = 'button, a, [role=button], [role=tab], [role=menuitem], [role=option], input, select, textarea, [name], [aria-label]';
  for (const el of box.querySelectorAll(q)) {
    if (!el.getClientRects().length || el.type === 'hidden') continue;
    const label = (el.getAttribute('aria-label') || el.getAttribute('title') || el.getAttribute('placeholder') ||
                   (el.innerText || el.value || '')).trim().replace(/\\s+/g, ' ').slice(0, 60);
    const field = el.getAttribute('name') || (el.closest('[name]') || {getAttribute: () => ''}).getAttribute('name') || '';
    if (!label && !field) continue;
    const key = el.tagName + '|' + label + '|' + field;
    if (seen.includes(key)) continue;
    seen.push(key);
    const modal = el.closest('.modal-content');
    out.push({tag: el.getAttribute('role') || el.tagName.toLowerCase(), label, field,
              editable: !(el.disabled || el.readOnly || el.closest('.o_readonly_modifier')),
              in: modal ? ((modal.querySelector('.modal-title') || {}).innerText || 'dialog').trim() : ''});
    if (out.length >= 60) break;
  }
  return out;
}"""


class Ui:
    """The 'ui' action of o.free. Resolves a target by meaning, never by CSS."""

    def __init__(self, o):
        self.o = o

    def _root(self, within):
        page = self.o.page
        if within:
            for scope in (page.locator(".modal-content").filter(has_text=within), page.get_by_role("tab", name=within),
                          page.locator(".o_notebook, .o_form_sheet, .o_list_renderer, .o_kanban_renderer").filter(has_text=within)):
                if scope.count():
                    return scope.last
            raise ToolError(f"o.free('ui', within={within!r}): no dialog, tab or block with that text is visible.", self.o.diagnose())
        modals = page.locator(".modal:not(.o_inactive_modal) .modal-content")
        return modals.last if modals.count() else page

    def candidates(self, root, name, field):
        found = []
        if field:
            found.append(root.locator(f"[name='{field}'] input, [name='{field}'] textarea, [name='{field}'] select, [name='{field}'] button, "
                                      f"[name='{field}'], th[data-name='{field}'], td[name='{field}']"))
        if name:
            for role in _ROLES:
                found.append(root.get_by_role(role, name=name))
            found.append(root.get_by_label(name))
            found.append(root.get_by_placeholder(name))
            found.append(root.get_by_text(name, exact=False))
            found.append(root.locator(f"[aria-label='{name}'], [title='{name}']"))
        out = []
        for loc in found:
            for i in range(min(loc.count(), 30)):
                el = loc.nth(i)
                try:
                    if el.is_visible():
                        out.append(el)
                except Exception:
                    continue
        return _unique(out)

    def __call__(self, op, name=None, field=None, within=None, value=None, nth=None, exact=False, timeout=10):
        if op not in UI_OPS:
            raise ToolError(f"o.free('ui') op {op!r} unknown. Ops: {', '.join(sorted(UI_OPS))}.")
        if not (name or field):
            raise ToolError("o.free('ui') needs name= (visible text, label, placeholder) or field= (the field's technical name).")
        o, ms = self.o, int(timeout * 1000)
        root = self._root(within)
        found = self.candidates(root, name, field)
        if exact and name:
            found = [e for e in found if _text(e).strip() == name.strip()] or found
        if op in _WRITE_OPS:
            inner = [e for e in found if _interactive(e)]
            found = inner or found
        elif op in ("click", "dblclick"):
            found = [e for e in found if _enabled(e)] or found
        if op == "count":
            return len(found)
        if nth is None and len(found) > 1 and (op in _WRITE_OPS or field):
            rank = [e for e in found if _interactive(e)]
            if len(rank) == 1:
                found = rank
        if not found:
            raise ToolError(f"o.free('ui', op={op!r}): nothing visible matches name={name!r} field={field!r} within={within!r}.\n" + render(controls(o, root)),
                            o.diagnose())
        if nth is None and len(found) > 1:
            lines = [f"  nth={i}: {_text(e)[:60]!r} {_describe(e)}" for i, e in enumerate(found[:10])]
            raise ToolError(f"o.free('ui', op={op!r}): {len(found)} visible matches for name={name!r} field={field!r}; pass nth=<index> or within=<dialog/tab text>:\n"
                            + "\n".join(lines), o.diagnose())
        el = found[nth or 0] if (nth or 0) < len(found) else None
        if el is None:
            raise ToolError(f"o.free('ui'): nth={nth} but only {len(found)} match(es).", o.diagnose())
        caption = f"{op} {name or field}"
        if op in ("wait", "text"):
            if op == "wait":
                el.wait_for(state=value or "visible", timeout=ms)
                return None
            return el.inner_text(timeout=ms)
        o.shot(caption + " (before)", [el])
        if op in ("click", "dblclick", "hover", "check", "uncheck"):
            getattr(el, op)(timeout=ms)
        elif op == "fill":
            el.fill(str(value), timeout=ms)
        elif op == "type":
            el.press_sequentially(str(value), timeout=ms)
        elif op == "press":
            el.press(str(value), timeout=ms)
        elif op == "select":
            el.select_option(label=str(value), timeout=ms)
        o.settle()
        o.shot(caption + " (after)")
        return None


def _unique(elements):
    out, boxes = [], []
    for el in elements:
        try:
            box = el.bounding_box()
            key = (round(box["x"]), round(box["y"]), round(box["width"]), round(box["height"])) if box else id(el)
        except Exception:
            key = id(el)
        if key not in boxes:
            boxes.append(key)
            out.append(el)
    return out


def _text(el):
    try:
        return el.get_attribute("aria-label") or el.get_attribute("title") or el.inner_text(timeout=500) or el.input_value(timeout=500) or ""
    except Exception:
        return ""


def _enabled(el):
    try:
        return el.is_enabled()
    except Exception:
        return True


def _interactive(el):
    """An input, textarea, select or editable block that is neither readonly nor disabled."""
    try:
        return bool(el.evaluate("e => (['INPUT','TEXTAREA','SELECT'].includes(e.tagName) || e.isContentEditable) && !e.readOnly && !e.disabled"))
    except Exception:
        return False


def _describe(el):
    return "(editable)" if _interactive(el) else "(readonly or not an input)"


def controls(o, root=None):
    try:
        handle = root.element_handle() if root is not None and hasattr(root, "element_handle") else None
        return o.page.evaluate(_CONTROLS_JS, handle)
    except Exception:
        return []


def render(items, limit=40):
    return "\n".join(f"  - {c['tag']}: {c['label']!r}" + (f" field={c['field']!r}" if c['field'] else "") + (" [readonly]" if not c['editable'] else "")
                     + (f" in dialog {c['in']!r}" if c['in'] else "") for c in items[:limit]) or "  (no visible controls)"


def suggest(items, words, limit=3):
    """Ready o.free('ui') calls for the controls whose label or field is closest to a string the failing command used."""
    scored = []
    for c in items:
        for w in words:
            for target in (c["label"], c["field"]):
                if target:
                    score = difflib.SequenceMatcher(None, str(w).casefold(), target.casefold()).ratio()
                    scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    calls, seen = [], set()
    for score, c in scored:
        if score < 0.35 or id(c) in seen:
            continue
        seen.add(id(c))
        key = f"name={c['label']!r}" if c["label"] else f"field={c['field']!r}"
        op = "fill" if c["tag"] in ("input", "textarea") else "click"
        calls.append(f"o.free('ui', why='<why the o.* method failed>', op={op!r}, {key}"
                     + (f", within={c['in']!r}" if c["in"] else "") + (", value='...'" if op == "fill" else "") + ")")
        if len(calls) >= limit:
            break
    return calls


def enrich(session, exc, call, args=(), kwargs=None):
    """Append the next step to any failure of an o.* command. Never raises: a failed diagnosis must not hide the original error."""
    try:
        if getattr(exc, "_oqa_gap", False) or call.startswith("o.free"):
            return
        items = controls(session)
        words = [a for a in [*args, *(kwargs or {}).values()] if isinstance(a, str) and 1 < len(a) < 80]
        calls = suggest(items, words)
        note = ("\nNo dedicated way worked here. Controls visible now:\n" + render(items)
                + ("\nTry: " + "\n     ".join(calls) if calls else "\nTry o.free('ui', why=..., op='click'|'fill'|..., name=<visible text> or field=<field name>)."))
        exc.args = ((str(exc.args[0]) if exc.args else str(exc)) + note,) + tuple(exc.args[1:])
        exc._oqa_gap = True
        diagnosis = getattr(exc, "diagnosis", None)
        if isinstance(diagnosis, dict):
            diagnosis["fallback"] = {"call": call, "controls": items[:40], "suggest": calls}
            try:
                from .inspect import snapshot
                diagnosis["fallback"]["dom"] = snapshot(session)
            except Exception:
                pass
    except Exception:
        pass
