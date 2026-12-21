"""Why a field or value cannot be on screen, told before any repair (Odoo's Form test asserts these up front).

- The model has no such field, or a selection field has no such choice: ScriptError (repair the script).
- The view keeps the field for a group the profile lacks: SettingMissing (the user enables the setting).
"""
from ..odoo import meta
from ..odoo.access import field_gap, rendered_columns
from .errors import FixtureNeeded, ScriptError, SettingMissing, norm
from .location import describe


def here(o):
    text = describe(o.where())
    return f" The screen shows {text}." if text else ""


def _context(form):
    """(model of the field, field names its view renders or None when unknown, parent model, embedded table)."""
    o = form.o
    table = getattr(form, "row_table", None)
    view = o._form_meta()
    if table:
        sub = next((f for f in (view or {}).get("fields", []) if f["name"] == table), None)
        names = rendered_columns(sub)
        try:
            relation = o.rpc.fields(o.model).get(table, {}).get("relation")
        except Exception:
            relation = None
        return relation, names, o.model, table
    return o.model, ({f["name"] for f in view["fields"]} if view else None), None, None


def raise_gap(o, gap):
    if gap["kind"] == "env":
        if getattr(o, "intent", None):
            o.intent.env_gap(o, gap)                  # a field the testcase requires, hidden by a group or setting: FAIL
        raise SettingMissing(gap["message"], dependency=gap["dependency"])
    raise ScriptError(gap["message"] + here(o) + " Repair the script.", o.diagnose())


def explain_absent(form, name):
    """Raise the precise reason a field has no widget, when the metadata proves one."""
    model, names, parent, _ = _context(form)
    if not model or (names is not None and name in names):
        return
    try:
        gap = field_gap(form.o.rpc, model, name, view_models=(parent,) if parent else ())
    except Exception:
        return
    if gap and (names is not None or gap["kind"] == "script"):
        raise_gap(form.o, gap)


def why_hidden(form, name, mod=None):
    """Sentence for a ToolError: which modifier hides or locks the field, from the view and the current values."""
    model, names, parent, table = _context(form)
    if names is not None and name not in names:
        return (f" The {table!r} lines of {parent} have no column {name!r}." if table
                else f" The form view of {model} has no field {name!r}.")
    view = form.o._form_meta()
    f = next((f for f in (view or {}).get("fields", []) if f["name"] == name), None) if not table else None
    if not f:
        return ""
    if mod == "readonly" and f.get("readonly") in (True, "1", "True"):
        return " It is always read-only on this form (computed or locked): do not set it, only check it."
    only = {k: (f.get(k) if k == mod or mod is None else False) for k in ("invisible", "readonly")}
    reason = meta.why({**f, **only}, form.values())
    return f" {reason}." if reason else ""


def missing_column(o, table, field):
    """An expect_line or lines.add column absent from the embedded table: unknown on the line model, or group-only."""
    try:
        relation = o.rpc.fields(o.model).get(table, {}).get("relation")
        gap = field_gap(o.rpc, relation, field, view_models=(o.model,)) if relation else None
    except Exception:
        return
    if gap:
        raise_gap(o, gap)


def impossible_value(o, name, expected):
    """A selection check whose expected value is not a choice of the field on screen proves nothing about the app."""
    if expected is None or isinstance(expected, bool) or not o.model:
        return
    location = o.where()
    if location.get("dialog"):
        return
    try:
        info = o.rpc.fields(o.model).get(name)
    except Exception:
        return
    if not isinstance(info, dict) or info.get("type") != "selection":
        return
    choices = info.get("selection") if isinstance(info.get("selection"), list) else []
    if not choices or any(norm(label) == norm(expected) for _, label in choices):
        return
    labels = ", ".join(repr(label) for _, label in choices)
    # Only a difference of letter case is the same choice. A technical key ('draft' of 'Quotation') may be another
    # record's word ('Draft' invoice): name it, but never suggest the label as the fix.
    same = next((label for _, label in choices if norm(label).casefold() == norm(expected).casefold()), None)
    if same:
        raise ScriptError(f"{o.model}.{name}: the screen shows {same!r}; the script expects {expected!r} (other letter case). "
                          f"Use equals={same!r}. Repair the script; this is not a verdict.", o.diagnose())
    raise ScriptError(f"{o.model}.{name} cannot be {expected!r}: its choices are {labels}.{here(o)} The check reads another "
                      "record than the testcase means (a button or smart button moved the screen), or the value is wrong. "
                      "Repair the script; this is not a verdict.", o.diagnose())


def selection_label(form, name, value):
    """A selection key ('service') becomes the label the screen shows ('Service'); labels pass unchanged."""
    model = _context(form)[0]
    try:
        info = form.o.rpc.fields(model).get(name) if isinstance(model, str) else None
    except Exception:
        return value
    if not isinstance(info, dict) or info.get("type") != "selection" or not isinstance(info.get("selection"), list):
        return value
    if any(norm(label) == norm(value) for _, label in info["selection"]):
        return value
    return next((label for key, label in info["selection"] if str(key) == str(value)), value)


def never_created(form, name, value):
    """Raise FixtureNeeded when a many2one is given a data.key value of this run that no record carries yet."""
    o = form.o
    keys = getattr(getattr(o, "data", None), "_keys", None)
    if not isinstance(keys, dict) or str(value) not in keys.values():
        return
    label = next(k for k, v in keys.items() if v == str(value))
    model = _context(form)[0]
    try:
        relation = o.rpc.fields(model).get(name, {}).get("relation") if isinstance(model, str) else None
    except Exception:
        relation = None
    if not isinstance(relation, str):
        return
    raise FixtureNeeded(o, relation, [["display_name", "=", value]], field=name, reason=(
        f"{name}: no {relation} named {value!r} exists. It is data.key({label!r}) of this run and nothing created it yet. "
        f"Create it before choosing it: over RPC in o.setup() when approved, or on screen with "
        f"o.form.create_related({name!r}, value, quick=True) (name only) or o.form.create_related({name!r}, value, field=...) "
        f"(Create and Edit)."))
