"""Python constraints of the Odoo models in a source folder, found without importing Odoo: `_sql_constraints` and `@api.constrains`.

These are the server-side rules the view does not show (for example: a ticket of type Incident needs a classification).
"""
import ast
import warnings
from pathlib import Path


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
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)         # Odoo addons have old-style escapes: not our noise to print
                tree = ast.parse(py.read_text(encoding="utf-8-sig", errors="replace"))
        except (OSError, SyntaxError):
            continue
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            model_names = []
            sql_cons = []
            py_cons = []
            for stmt in node.body:
                if isinstance(stmt, ast.Assign):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name) and target.id in ("_name", "_inherit"):
                            try:
                                val = ast.literal_eval(stmt.value)
                            except (ValueError, SyntaxError):
                                val = None
                            if isinstance(val, str):
                                model_names.append(val)
                            elif isinstance(val, (list, tuple)):
                                model_names.extend(x for x in val if isinstance(x, str))
                        elif isinstance(target, ast.Name) and target.id == "_sql_constraints":
                            try:
                                val = ast.literal_eval(stmt.value)
                            except (ValueError, SyntaxError):
                                val = None
                            if isinstance(val, (list, tuple)):
                                for item in val:
                                    if isinstance(item, (list, tuple)) and len(item) >= 3:
                                        sql_cons.append({"name": str(item[0]), "rule": str(item[1]), "message": str(item[2])})
                elif isinstance(stmt, ast.FunctionDef):
                    for dec in stmt.decorator_list:
                        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr == "constrains":
                            fields = [a.value for a in dec.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                            msgs = []
                            for sub in ast.walk(stmt):
                                if isinstance(sub, ast.Raise) and isinstance(sub.exc, ast.Call):
                                    for arg in sub.exc.args[:1]:
                                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                                            msgs.append(arg.value)
                                        elif isinstance(arg, ast.Call) and arg.args and isinstance(arg.args[0], ast.Constant) and isinstance(arg.args[0].value, str):
                                            msgs.append(arg.args[0].value)
                            py_cons.append({"method": stmt.name, "fields": fields, "messages": msgs[:3]})
            for m in dict.fromkeys(model_names):
                if wanted and m not in wanted:
                    continue
                if sql_cons or py_cons:
                    bucket = found.setdefault(m, {"sql": [], "python": []})
                    bucket["sql"].extend(sql_cons)
                    bucket["python"].extend(py_cons)
    return found
