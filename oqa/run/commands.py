"""Record direct commands from testcase scripts, without counting internal helpers."""
import ast
import time
from collections import Counter

from ..ui.errors import Blocked, ExpectFailed, FileNeeded, FixtureNeeded

_FAILURE_STATUS = {ExpectFailed: "expectation_failed", Blocked: "blocked", FixtureNeeded: "fixture_needed", FileNeeded: "fixture_needed"}

class _CommandCalls(ast.NodeTransformer):
    def visit_Call(self, node):
        self.generic_visit(node)
        owner, parts = node.func, []
        while isinstance(owner, ast.Attribute):
            parts.append(owner.attr)
            owner = owner.value
        if not parts or not isinstance(owner, ast.Name) or owner.id not in {"o", "data"}:
            return node
        name = ".".join([owner.id, *reversed(parts)])
        if name in {"o.step", "o.setup"}:
            return node
        return ast.copy_location(
            ast.Call(ast.Name("_oqa_command", ast.Load()), [ast.Constant(name), node.func, *node.args], node.keywords),
            node,
        )


def compile_unit(body, filename):
    module = _CommandCalls().visit(ast.Module(body=body, type_ignores=[]))
    return compile(ast.fix_missing_locations(module), filename, "exec")


def record_commands(commands):
    def call(name, method, /, *args, **kwargs):
        started = time.monotonic()
        status, error = "ok", ""
        try:
            return method(*args, **kwargs)
        except Exception as exc:
            status, error = _FAILURE_STATUS.get(type(exc), "error"), type(exc).__name__
            raise
        finally:
            owner = getattr(method, "__self__", None)
            session = getattr(owner, "o", owner)
            current = getattr(session, "current", None)
            commands.append({"name": name, "status": status, "error_type": error,
                             "step": (current or {}).get("n"),
                             "seconds": round(time.monotonic() - started, 3)})
    return call


def command_counts(result):
    return dict(Counter(x["status"] for x in result.get("commands", [])))


def summarize_commands(events):
    """Keep live and replay counts separate, including failures outside a recorded command."""
    counts = {"run": Counter(), "replay": Counter()}
    for event in events:
        kind, data = event["kind"], event["data"]
        if kind not in counts:
            continue
        measured = data.get("commands") or {}
        counts[kind].update(measured)
        if not measured:
            counts[kind]["unmeasured_attempts"] += 1
        if (data.get("verdict") or data.get("status")) == "ERROR" and not measured.get("error"):
            counts[kind]["execution_errors"] += 1
    summary = {}
    for kind, count in counts.items():
        total = sum(count[key] for key in ("ok", "error", "expectation_failed", "blocked", "fixture_needed"))
        summary[kind] = dict(count, total=total, error_pct=round(100 * count["error"] / total, 2) if total else None)
    return summary
