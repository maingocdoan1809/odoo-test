"""Check a script against the views the profile gets, before a browser opens or a record is created.

Like Odoo's Form test (get_views as the user, then `assert field_info is not None, "was not found in the view"`):
while the script stays on a screen opened with o.open(xmlid), every field it sets or checks on the form, and every
column it fills or checks in an embedded table, must be in that view. When one is not, the reason decides:
- a group or setting the profile lacks: the case is blocked for the user (ENV), no live run, no data;
- otherwise the script is wrong (SCRIPT) and goes back to the agent like a lint problem.
Calls after a button, dialog, smart button or breadcrumb are skipped: the screen is then known only at run time.
"""
import ast

from ..odoo.access import field_gap, rendered_columns, similar
from ..ui.totals import TOTALS

STAYS = {"o.new", "o.form.save", "o.form.discard", "o.form.lines.add", "o.form.lines.set", "o.notebook.open", "o.observe",
         "o.list.search", "o.list.filter", "o.list.clear", "o.list.group"}
OPENS_FORM = {"o.new", "o.list.open_row", "o.list.open", "o.goto_record"}
SKIP_KW = {"row", "replace_tags", "control", "equals", "contains", "matches", "empty"}


def _calls(body):
    """o.* calls of the script in execution order (statements in order, nested blocks included)."""
    for stmt in body:
        if isinstance(stmt, (ast.With, ast.If, ast.For, ast.While, ast.Try)):
            for item in getattr(stmt, "items", []):
                yield from (n for n in ast.walk(item.context_expr) if isinstance(n, ast.Call))
            yield from _calls(stmt.body)
            yield from _calls(getattr(stmt, "orelse", []))
            continue
        nested = sorted((n for n in ast.walk(stmt) if isinstance(n, ast.Call)), key=lambda n: (n.lineno, n.col_offset))
        yield from nested


def _const(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _setup_fields(rpc, name, model, call):
    try:
        fields = rpc.fields(model)
    except Exception:
        return []
    if not isinstance(fields, dict) or not fields:
        return []
    out = []
    for kw in call.keywords:
        if kw.arg and kw.arg != "key" and kw.arg not in fields:
            close = similar(rpc, model, kw.arg)
            out.append(f"Line {call.lineno}: preflight: {name}({model!r}): {model} has no field {kw.arg!r} on this Odoo."
                       + (f" Close fields: {', '.join(close)}." if close else ""))
    return out


HIDDEN = ("1", True, "True", "true")


def _always_hidden(model, name, fields):
    """The view Odoo sends this profile hides the field for good (invisible="1"): no condition can show it.
    Odoo does this when a Settings option or a group the profile lacks gates the field, so no script can reach it."""
    info = fields.get(name)
    if not info or info.get("invisible") not in HIDDEN:
        return None
    return {"message": f"{model}.{name} ({info.get('label') or name}) is always hidden on this screen for this profile: the view "
                       "Odoo sends has it as invisible=1, which Odoo does when a Settings option, a group or an app this profile "
                       "lacks controls it. Enable it in Odoo Settings (or use a profile that has it); no script can operate it now.",
            "dependency": {"kind": "hidden", "field": f"{model}.{name}"}}


def check(source, screen_of, rpc, intent=None):
    """(blocker message or "", dependency or None, [script problems]).
    A field the approved testcase requires is never a blocker or a script problem here: the run shows it on screen and the
    verdict is FAIL with evidence (ui.intent). Only a model without the field, or a module that is not installed, stays."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return "", None, []
    fn = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "test"), None)
    if fn is None:
        return "", None, []
    model, form, view = None, None, None
    problems, seen = [], set()

    current = {"step": None}

    def required(name):
        return bool(intent) and intent.requires_field_at(current["step"], name)

    def gap(line, field_model, name, names, parent=None, what="form"):
        if (field_model, name) in seen or name in names:
            return None
        seen.add((field_model, name))
        try:
            reason = field_gap(rpc, field_model, name, view_models=(parent,) if parent else ())
        except Exception:
            reason = None
        if required(name) and (reason is None or (reason["kind"] == "env" and (reason.get("dependency") or {}).get("kind") != "module")):
            return None                      # judged on screen at run time
        if reason and reason["kind"] == "env":
            return reason
        text = reason["message"] if reason else (
            f"the {what} of {parent or field_model} has no {'column' if parent else 'field'} {name!r} for this profile")
        problems.append(f"Line {line}: preflight: {text} Fields there: {', '.join(sorted(names)[:40])}.")
        return None

    for call in _calls(fn.body):
        name = ast.unparse(call.func)
        if name in {"data.create", "data.write"} and call.args and _const(call.args[0]):
            problems.extend(_setup_fields(rpc, name, _const(call.args[0]), call))
            continue
        if name == "o.step":
            current["step"] = call.args[0].value if call.args and isinstance(call.args[0], ast.Constant) else None
        if not name.startswith("o.") or name in {"o.step", "o.setup"}:
            continue
        kwargs = {kw.arg: kw.value for kw in call.keywords if kw.arg}
        if name == "o.open":
            xmlid = _const(call.args[0]) if call.args else None
            try:
                scr = screen_of(xmlid) if xmlid else None
            except Exception:
                scr = None
            model = (scr or {}).get("model")
            form = ((scr or {}).get("views") or {}).get("form")
            view = "form" if (len(call.args) > 1 or "record" in kwargs) else "records"
            continue
        if name in OPENS_FORM:
            view = "form"
            continue
        if name not in STAYS and not (name.startswith(("o.expect_", "o.form.")) and "open" not in name):
            model = form = view = None
            continue
        if not (model and form and view == "form"):
            continue
        fields = {f["name"]: f for f in form["fields"]}
        reason = None
        if name == "o.form.set":
            for key in kwargs:
                reason = reason or gap(call.lineno, model, key, set(fields)) or (None if required(key) else _always_hidden(model, key, fields))
        elif name == "o.expect_field" and call.args and _const(call.args[0]):
            shown = set(fields) | (set(TOTALS) if "tax_totals" in fields else set())     # totals live in tax_totals
            target = _const(call.args[0])
            reason = gap(call.lineno, model, target, shown) or (None if required(target) else _always_hidden(model, target, fields))
        elif name in {"o.expect_visible", "o.expect_absent"} and "field" in kwargs:
            target = _const(kwargs["field"])
            if target is not None and target not in fields and any(b["name"] == target for b in form.get("buttons", [])):
                problems.append(f"Line {call.lineno}: preflight: {target!r} is a button on this screen. "
                                f"Use {name}(button={target!r}).")
        elif name in {"o.form.lines.add", "o.form.lines.set", "o.expect_line"} and call.args and _const(call.args[0]):
            table = _const(call.args[0])
            hidden = _always_hidden(model, table, fields)
            if hidden:
                access = field_gap(rpc, model, table)
                if access and access["kind"] == "env":
                    hidden = access
            reason = gap(call.lineno, model, table, set(fields)) or hidden
            sub = fields.get(table, {})
            columns = rendered_columns(sub)
            relation = sub.get("relation")
            if not reason and columns and relation:
                for key in kwargs:
                    if key not in SKIP_KW:
                        reason = reason or gap(call.lineno, relation, key, columns, parent=model, what=f"{table!r} table")
        if reason:
            dependency = reason["dependency"] or {}
            if intent is not None and dependency.get("kind") == "hidden":
                visible = [f for f in fields.values() if f.get("invisible") not in HIDDEN and f.get("readonly") not in HIDDEN]
                visible.sort(key=lambda f: not bool(f.get("selection")))
                alternatives = ", ".join(f"{f['name']} ({f.get('label') or f['name']})" for f in visible[:18])
                problems.append(f"Line {call.lineno}: preflight: {dependency['field']} is a hidden field in this view. "
                                "Use the visible control that represents the approved operation. "
                                f"Editable controls in this form: {alternatives}.")
                continue
            return reason["message"], reason["dependency"], []
    return "", None, problems
