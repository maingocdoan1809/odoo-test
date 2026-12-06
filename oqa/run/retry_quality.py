"""Compare repaired scripts with the operations that actually reached a UI failure."""
import ast
import re

from .. import OqaError
from .script_units import _step_no, units


def _statements(body, line=None, scope=()):
    for stmt in body:
        if line is not None and stmt.lineno > line:
            continue
        if _step_no(stmt) is not None:
            yield from _statements(stmt.body, line, scope)
        elif isinstance(stmt, ast.With) and any(ast.unparse(item.context_expr) == "o.setup()" for item in stmt.items):
            setup_scope = (*scope, *(ast.dump(item) for item in stmt.items))
            yield from _statements(stmt.body, line, setup_scope)
        elif isinstance(stmt, ast.Pass) or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)):
            continue
        elif not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
                  and ast.unparse(stmt.value.func) in {"o.observe", "o.where"}):
            yield scope, ast.dump(stmt)


def _prefix(source, step, line=None):
    return tuple(
        (number, tuple(_statements(body, line if number == step else None)))
        for number, body in units(source)
        if number is None or (step is not None and isinstance(number, int) and number <= step)
    )


def _script_key(source):
    try:
        return ast.dump(ast.parse(source))
    except SyntaxError:
        return source.strip()


class RetryHistory:
    def __init__(self):
        self.failed = []
        self.scripts = set()
        self.pass_evidence = set()

    def repeated_pass(self, result):
        """A repeat with the same UI checks is ready for judgement, not another speculative rewrite."""
        if result["verdict"] != "PASS":
            return False
        keys = sorted(filter(None, result.get("run_keys", [])), key=len, reverse=True)

        def normalize(detail):
            for key in keys:
                detail = detail.replace(key, "<run value>")
            return re.sub(r"#\d+(?=\s|$)", "#<record>", detail)

        proof = tuple(
            (s["n"],
             tuple((c.get("kind"), normalize(c.get("detail", "")), normalize(c.get("at", ""))) for c in s.get("checks", [])),
             tuple((o["field"], o["kind"], o["position"], normalize(o["record"])) for o in s.get("embedded_opens", [])))
            for s in result.get("steps", [])
        )
        repeated = proof in self.pass_evidence
        self.pass_evidence.add(proof)
        return repeated

    def record(self, source, result):
        """Return the actual failing operation when the runner recorded its source line."""
        if result["verdict"] == "PASS":
            return None
        self.scripts.add(_script_key(source))
        call = next((call for call in reversed(result.get("commands", [])) if call["status"] != "ok"), None)
        if not call or not call.get("line"):
            return None
        step = call.get("step")
        if step is None:
            step = next((n for n, body in units(source) if any(
                stmt.lineno <= call["line"] <= stmt.end_lineno for stmt in body)), None)
        signature = _prefix(source, step, call["line"])
        entry = (step, call["name"], signature)
        if entry not in self.failed:
            self.failed.append(entry)
        return call

    def unchanged_failure(self, source):
        """A candidate must change the executable prefix, including the failing operation."""
        prefixes = {}
        try:
            for step, operation, failed in reversed(self.failed):
                if step not in prefixes:
                    prefixes[step] = _prefix(source, step)
                candidate = prefixes[step]
                if (len(candidate) == len(failed)
                        and candidate[:-1] == failed[:-1]
                        and candidate[-1][0] == failed[-1][0]
                        and candidate[-1][1][:len(failed[-1][1])] == failed[-1][1]):
                    return step, operation
        except (OqaError, SyntaxError):
            return None
        return None

    def previously_failed(self, source):
        return _script_key(source) in self.scripts
