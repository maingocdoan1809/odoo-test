"""Split a script into its preparation and its step units."""
import ast

from .. import OqaError


def _step_no(stmt):
    if isinstance(stmt, ast.With):
        for item in stmt.items:
            c = item.context_expr
            if (isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Name)
                    and c.func.value.id == "o" and c.func.attr == "step" and c.args and isinstance(c.args[0], ast.Constant)):
                return c.args[0].value
    return None


def units(source):
    tree = ast.parse(source)
    fn = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "test"), None)
    if fn is None:
        raise OqaError("The script has no `def test(o, data):`.")
    declarations = [n for n in tree.body if n is not fn and isinstance(n, (ast.Import, ast.ImportFrom, ast.FunctionDef))]
    out, pending = [(None, declarations)], []
    for stmt in fn.body:
        n = _step_no(stmt)
        if n is None:
            (out[0][1] if len(out) == 1 else pending).append(stmt)
            continue
        out.append((n, pending + [stmt]))
        pending = []
    if pending:
        out[-1][1].extend(pending)
    return out
