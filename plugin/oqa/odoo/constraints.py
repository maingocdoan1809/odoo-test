"""Python constraints of the Odoo models in a source folder, found without importing Odoo: `_sql_constraints` and `@api.constrains`.

These are the server-side rules the view does not show (for example: a ticket of type Incident needs a classification).
"""
import ast
import warnings
from pathlib import Path


def _literal(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError):
        return None


def _text(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _raised_messages(function):
    """The literal text of every `raise Error("...")` or `raise Error(_("..."))` in a function."""
    found = []
    for node in ast.walk(function):
        if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args):
            continue
        message = node.exc.args[0]
        if isinstance(message, ast.Call) and message.args:
            message = message.args[0]
        if _text(message) is not None:
            found.append(_text(message))
    return found


def _class_rules(node):
    """(model names, SQL constraints, Python constraints) of one class."""
    names, sql, python = [], [], []
    for stmt in node.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                attribute = target.id if isinstance(target, ast.Name) else None
                if attribute in ("_name", "_inherit"):
                    value = _literal(stmt.value)
                    names += [value] if isinstance(value, str) else [x for x in value if isinstance(x, str)] if isinstance(value, (list, tuple)) else []
                elif attribute == "_sql_constraints":
                    value = _literal(stmt.value)
                    sql += [{"name": str(item[0]), "rule": str(item[1]), "message": str(item[2])}
                            for item in (value if isinstance(value, (list, tuple)) else ()) if isinstance(item, (list, tuple)) and len(item) >= 3]
        elif isinstance(stmt, ast.FunctionDef):
            for decorator in stmt.decorator_list:
                if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute) and decorator.func.attr == "constrains":
                    fields = [_text(arg) for arg in decorator.args if _text(arg) is not None]
                    python.append({"method": stmt.name, "fields": fields, "messages": _raised_messages(stmt)[:3]})
    return names, sql, python


def _worth_parsing(text, wanted):
    """Parsing every file of an Odoo source tree is slow: most hold no constraint, or none of a wanted model."""
    return ("_sql_constraints" in text or "constrains" in text) and (not wanted or any(model in text for model in wanted))


def scan(source_dir, models=None):
    """Static AST scan of Odoo Python models for _sql_constraints and @api.constrains (no Odoo import needed)."""
    root = Path(source_dir) if source_dir else None
    if not root or not root.is_dir():
        return {}
    wanted = set(models) if models else None
    found = {}
    for py in root.rglob("*.py"):
        if any(part.startswith(".") or part == "__pycache__" for part in py.parts):
            continue
        try:
            text = py.read_text(encoding="utf-8-sig", errors="replace")
            if not _worth_parsing(text, wanted):
                continue
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)         # Odoo addons have old-style escapes: not our noise to print
                tree = ast.parse(text)
        except (OSError, SyntaxError):
            continue
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            names, sql, python = _class_rules(node)
            if not (sql or python):
                continue
            for model in dict.fromkeys(names):
                if not wanted or model in wanted:
                    bucket = found.setdefault(model, {"sql": [], "python": []})
                    bucket["sql"].extend(sql)
                    bucket["python"].extend(python)
    return found
