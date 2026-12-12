"""Check every `o.*` and `data.*` call against the real library before a browser opens.

A model that invents `o.list.open` or passes a keyword a method does not have costs one whole repair round. The names and
signatures are read from the live classes, so the check follows the library and needs no list to maintain."""
import ast
import difflib
import inspect
import tempfile
from functools import lru_cache
from unittest.mock import MagicMock


@lru_cache(maxsize=1)
def _root():
    from ..ui.session import Odoo      # imported late: the library pulls in playwright types
    return Odoo(MagicMock(), MagicMock(), evidence_dir=tempfile.mkdtemp(prefix="oqa-api-"))


def _chain(node):
    """Return the public API root and attribute names for a plain attribute chain."""
    names = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name) and node.id in ("o", "data") and names:
        return [node.id, *reversed(names)]
    return None


def _public(obj):
    return [a for a in dir(obj) if not a.startswith("_")]


def _suggest(obj, name):
    names = _public(obj)
    close = difflib.get_close_matches(name, names, n=4, cutoff=0.5)
    close += [n for n in names if (name in n or n in name) and n not in close and len(n) > 2][:4 - len(close)]
    return f" Did you mean: {', '.join(close)}?" if close else f" Available: {', '.join(names[:12])}..."


def _signature_problem(fn, call):
    if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
        return None
    try:
        signature = inspect.signature(fn)
        signature.bind(*[None] * len(call.args), **{k.arg: None for k in call.keywords})
    except TypeError as err:
        return f"{err}. Signature: {signature}"
    except ValueError:
        return None
    return None


def check(tree, root=None):
    """Problems for calls whose attribute or arguments the library does not have. Unresolvable chains are left alone."""
    from ..ui.data import Data

    root = root or _root()
    fixture_api = Data.__new__(Data)
    problems = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        chain = _chain(node.func)
        if not chain or len(chain) < 2:
            continue
        label = chain[0]
        obj = root if label == "o" else fixture_api
        for part in chain[1:]:
            if part.startswith("_"):
                break
            try:
                found = getattr(obj, part)
            except AttributeError:
                problems.append(f"Line {node.lineno}: {label} has no `{part}`.{_suggest(obj, part)}")
                break
            except Exception:           # a property that needs a live page: cannot judge it here
                break
            obj, label = found, f"{label}.{part}"
        else:
            if callable(obj):
                problem = _signature_problem(obj, node)
                if problem:
                    problems.append(f"Line {node.lineno}: {label}(...) {problem}")
    return problems
