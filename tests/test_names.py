"""Every module of oqa must have no undefined global name (catches a bad split before a real run)."""
import ast
import builtins
import pathlib

import oqa


def _undefined(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    defined = set(dir(builtins)) | {"__file__", "__name__"}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(n.name)
            if not isinstance(n, ast.ClassDef):
                a = n.args
                defined |= {x.arg for x in a.args + a.kwonlyargs + a.posonlyargs} | {x.arg for x in (a.vararg, a.kwarg) if x}
        elif isinstance(n, ast.Lambda):
            defined |= {x.arg for x in n.args.args}
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            defined |= {(x.asname or x.name).split(".")[0] for x in n.names}
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            defined.add(n.id)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            defined.add(n.name)
        elif isinstance(n, ast.arg):
            defined.add(n.arg)
    return sorted({n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in defined})


def test_no_undefined_names():
    root = pathlib.Path(oqa.__file__).parent
    bad = {str(p.relative_to(root)): u for p in root.rglob("*.py") if (u := _undefined(p))}
    assert not bad, bad
