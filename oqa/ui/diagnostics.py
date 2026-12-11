"""Read-only context for explaining a hidden control."""
import re


def expression_values(o, expr):
    """Form values plus the saved record's fields the expression needs (read-only, for diagnosis only)."""
    try:
        values = o.form.values()
    except Exception:
        values = {}
    rpc = getattr(o, "rpc", None)
    model = getattr(o, "model", None)
    if not expr or rpc is None or not model:
        return values
    try:
        info = rpc.fields(model)
    except Exception:
        return values
    names = [n for n in dict.fromkeys(re.findall(r"[A-Za-z_]\w*", str(expr))) if n in info and n not in values]
    if not names:
        return values
    try:
        record = o.form.record_id()
        rows = rpc.call(model, "read", [[record]], {"fields": names}) if record is not None else []
    except Exception:
        return values
    if rows:
        values = {**values, **{n: rows[0][n] for n in names if n in rows[0]}}
    return values


def hidden_button_reason(o, name, label, hint):
    """Sentence for "Button is not visible": the view's live condition and the controls shown. A button the approved testcase
    requires that the view hides raises the FAIL here (ui.intent) instead of becoming a tool error."""
    from ..odoo import meta
    reason = ""
    form = o._form_meta() if name else None
    if form:
        b = next((b for b in form["buttons"] if b["name"] == name or b.get("action") == name), None)
        if b and b.get("invisible"):
            o.intent.button(o, name, label, b)
            detail = meta.why({"name": name, "invisible": b["invisible"], "readonly": False}, expression_values(o, b["invisible"]))
            condition = detail or f"{name} is hidden when `{b['invisible']}`"
            reason = f" Live view condition: {condition}."
    shown = [x for x in (hint.get("controls") or []) if not x.get("disabled")]
    if shown:
        reason += " Currently visible controls: " + ", ".join(
            f"{x.get('name') or x.get('role') or x.get('tag')} {x.get('label')!r}" for x in shown[:20]) + "."
    return reason
