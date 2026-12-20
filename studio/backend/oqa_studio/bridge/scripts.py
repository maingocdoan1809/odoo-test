"""Structural validation before OQA lint and runtime gates are applied."""

import ast
from functools import lru_cache
import re

from oqa.run import prompts


class ScriptRejected(ValueError):
    pass


@lru_cache(maxsize=1)
def _calls() -> set[str]:
    documented = {item.strip() for item in re.findall(r"\b(?:o|data)(?:\.[A-Za-z][A-Za-z_0-9]*)+\s*(?=\()", prompts.api())}
    return (documented | {"o.step", "o.setup"}) - {"o.shared"}


_SAFE_CALLS = {"abs", "all", "any", "bool", "dict", "enumerate", "float", "int", "len", "list", "max", "min",
               "range", "round", "set", "sorted", "str", "sum", "tuple", "zip"}
_SETUP_CALLS = {"data.create", "data.create_many", "data.call", "data.mail_in"}
_SYNTAX = (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.BinOp, ast.BoolOp, ast.Break, ast.Call, ast.Compare,
           ast.Constant, ast.Continue, ast.Dict, ast.Expr, ast.For, ast.FormattedValue, ast.If, ast.IfExp, ast.JoinedStr,
           ast.List, ast.Name, ast.Pass, ast.Return, ast.Set, ast.Slice, ast.Subscript, ast.Tuple, ast.UnaryOp, ast.With,
           ast.keyword, ast.withitem, ast.expr_context, ast.operator, ast.unaryop, ast.boolop, ast.cmpop)


def _dotted(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


class _ScriptCheck(ast.NodeVisitor):
    def __init__(self):
        self.setup = False

    def generic_visit(self, node):
        if not isinstance(node, _SYNTAX):
            raise ScriptRejected(f"Line {getattr(node, 'lineno', '?')}: unsupported Python structure {type(node).__name__}")
        super().generic_visit(node)

    def visit_Name(self, node):
        if node.id.startswith("_") or isinstance(node.ctx, ast.Store) and node.id in _SAFE_CALLS | {"o", "data"}:
            raise ScriptRejected(f"Line {node.lineno}: reserved name {node.id}")
        if node.id in _SAFE_CALLS | {"o", "data"} and isinstance(node.ctx, ast.Load):
            raise ScriptRejected(f"Line {node.lineno}: tool namespaces and builtins cannot be assigned or passed")

    def visit_With(self, node):
        previous = self.setup
        self.setup = previous or any(isinstance(item.context_expr, ast.Call) and _dotted(item.context_expr.func) == "o.setup"
                                     for item in node.items)
        try:
            self.generic_visit(node)
        finally:
            self.setup = previous

    def visit_Call(self, node):
        name = _dotted(node.func)
        if name not in _SAFE_CALLS | _calls():
            raise ScriptRejected(f"Line {node.lineno}: call is outside the OQA script API: {name or 'dynamic call'}")
        if name in _SETUP_CALLS and not self.setup:
            raise ScriptRejected(f"Line {node.lineno}: {name} requires an OQA setup block")
        for arg in node.args:
            self.visit(arg)
        for keyword in node.keywords:
            self.visit(keyword.value)


def check_script(source: str) -> None:
    if len(source.encode("utf-8")) > 100_000:
        raise ScriptRejected("OQA script exceeds the maximum size")
    try:
        script = ast.parse(source)
    except (SyntaxError, RecursionError) as exc:
        raise ScriptRejected("OQA script has invalid Python syntax") from exc
    body = [item for item in script.body if not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant)
                                                 and isinstance(item.value.value, str))]
    if len(body) != 1 or not isinstance(body[0], ast.FunctionDef) or body[0].name != "test":
        raise ScriptRejected("Expected a single top-level def test(o, data)")
    function = body[0]
    args = function.args
    if (function.decorator_list or function.returns or function.type_params or args.posonlyargs or args.kwonlyargs
            or args.vararg or args.kwarg or args.defaults or [arg.arg for arg in args.args] != ["o", "data"]
            or any(arg.annotation for arg in args.args)):
        raise ScriptRejected("Expected the exact test(o, data) signature")
    try:
        validator = _ScriptCheck()
        for item in function.body:
            validator.visit(item)
    except RecursionError as exc:
        raise ScriptRejected("OQA script nesting is too deep") from exc
