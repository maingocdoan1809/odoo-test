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
