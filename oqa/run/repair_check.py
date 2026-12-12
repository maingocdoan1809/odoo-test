"""Failure-key and repeated-repair checks used by `oqa.run.repair`."""
import ast
import re

from .. import OqaError
from .script_units import units


def failure_key(step, result):
    """Keep separate repair budgets for different failures within a single step."""
    error = (result.get("error") or "").split(" (script line", 1)[0]
    for key in sorted(result.get("run_keys") or (), key=len, reverse=True):
        if key:
            error = error.replace(key, "<run value>")
    error = re.sub(r"\b(?:202\d{5}-\d{6}-[0-9a-f]+|[A-Z]{2,8}\d{5,})\b", "<run value>", error)
    command = next((c for c in reversed(result.get("commands", [])) if c.get("status") != "ok"), {})
    if "selectmenu" in error.casefold() or "no choice matches" in error.casefold():
        error = re.split(r"\b(?:for|matches)\b", error, maxsplit=1)[0]
    return step, result["verdict"], command.get("name"), error.casefold().split("\n", 1)[0]


class _NormalizeChoice(ast.NodeTransformer):
    def visit_Constant(self, node):
        if isinstance(node.value, str):
            return ast.copy_location(ast.Constant(node.value.casefold()), node)
        return node


def _repeats_choice(code, candidate, result):
    error = result.get("error", "").casefold()
    if "selectmenu" not in error and "no choice matches" not in error:
        return False
    try:
        return ast.dump(_NormalizeChoice().visit(ast.parse(code))) == ast.dump(
            _NormalizeChoice().visit(ast.parse(candidate)))
    except SyntaxError:
        return False


def _same_operations_before_failure(previous, candidate, step):
    def operations(source):
        observed = []
        for n, statements in units(source):
            if n is not None and n > step:
                break
            for stmt in statements:
                for node in ast.walk(stmt):
                    if isinstance(node, ast.Call):
                        name = ast.unparse(node.func)
                        if name.startswith(("o.", "data.")) and not name.startswith("o.expect_") and name not in {
                            "o.step", "o.observe",
                        }:
                            observed.append(ast.dump(node))
        return observed

    try:
        return operations(previous) == operations(candidate)
    except (SyntaxError, OqaError):
        return False
