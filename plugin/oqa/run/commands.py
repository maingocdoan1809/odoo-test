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
            ast.Call(ast.Name("_oqa_command", ast.Load()), [ast.Constant((name, node.lineno)), node.func, *node.args], node.keywords),
            node,
        )


def compile_unit(body, filename):
    module = _CommandCalls().visit(ast.Module(body=body, type_ignores=[]))
    return compile(ast.fix_missing_locations(module), filename, "exec")


def _locate(session, commands, name):
    """Record where a screen-changing command left the browser, when that changed (Form.from_action in Odoo tests)."""
    if session is None or not name.startswith("o.") or name.startswith(("o.expect_", "o.observe", "o.where")):
        return None
    try:
        from ..ui.location import describe
        here = describe(session.where())
    except Exception:
        return None
    last = next((c["at"] for c in reversed(commands) if c.get("at")), None)
    return here if here and here != last else None


def record_commands(commands, screen=None):
    def call(name, method, /, *args, **kwargs):
        name, line = name if isinstance(name, tuple) else (name, None)
        started = time.monotonic()
        status, error = "ok", ""
        try:
            return method(*args, **kwargs)
        except Exception as exc:
            status, error = _FAILURE_STATUS.get(type(exc), "error"), type(exc).__name__
            if status == "error" and screen is not None:
                from ..ui.gap import enrich
                enrich(screen, exc, name, args, kwargs)
            raise
        finally:
            owner = getattr(method, "__self__", None)
            session = getattr(owner, "o", owner)
            current = getattr(session, "current", None)
            entry = {"name": name, "status": status, "error_type": error,
                     "step": (current or {}).get("n"),
                     "seconds": round(time.monotonic() - started, 3)}
            if line is not None:
                entry["line"] = line
            at = _locate(screen, commands, name)
            if at:
                entry["at"] = at
            commands.append(entry)
    return call


def command_counts(result):
    return dict(Counter(x["status"] for x in result.get("commands", [])))


def can_restart_lookup(old, new, calls):
    """Reuse earlier steps when the failed prefix only navigated and the fix opens its view again."""
    lookups = {"o.list.search", "o.list.open_row"}
    checks = {"o.expect_rows", "o.expect_page", "o.expect_count"}
    nav = {"o.open", "o.list.filter", "o.list.switch", "o.list.clear", "o.list.page"} | lookups | checks
    if not calls or (calls[-1]["name"], calls[-1]["status"]) not in (
            {(name, "error") for name in lookups} | {(name, "expectation_failed") for name in checks}):
        return False

    def direct(statement):
        call = statement.value if isinstance(statement, ast.Expr) else None
        if isinstance(call, ast.Call) and all(node is call or not isinstance(node, ast.Call) for node in ast.walk(call)):
            return ast.unparse(call.func)
        return None

    if len(old) != 1 or len(new) != 1 or not isinstance(old[0], ast.With) or not isinstance(new[0], ast.With):
        return False
    if not new[0].body or direct(new[0].body[0]) != "o.open":
        return False
    names = [command["name"] for command in calls]
    return (len(old[0].body) >= len(names) and set(names) <= nav
            and names == [direct(stmt) for stmt in old[0].body[:len(names)]]
            and all(command["status"] == "ok" for command in calls[:-1]))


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
        if (data.get("attempt_status") or data.get("verdict") or data.get("status")) == "ERROR" and not measured.get("error"):
            counts[kind]["execution_errors"] += 1
    summary = {}
    for kind, count in counts.items():
        total = sum(count[key] for key in ("ok", "error", "expectation_failed", "blocked", "fixture_needed"))
        summary[kind] = dict(count, total=total, error_pct=round(100 * count["error"] / total, 2) if total else None)
    return summary
