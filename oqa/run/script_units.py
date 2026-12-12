"""Split a script into its preparation and step units, and decide when a repair may resume on the same page."""
import ast
import re
from pathlib import Path

from .. import OqaError
from .commands import can_restart_lookup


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


def _hidden_button_failure(result):
    error = (result or {}).get("error", "")
    return "Button " in error and "not visible here" in error


def _hidden_button_name(result):
    match = re.search(r"Button '([^']+)' is not visible here", (result or {}).get("error", ""))
    return match.group(1) if match else ""


def _missing_file(result):
    """Name of the input file a FileNeeded failure asked for."""
    diagnosis = (result or {}).get("diagnosis") or {}
    if diagnosis.get("file"):
        return str(diagnosis["file"])
    match = re.search(r"Input file '([^']+)' is missing", (result or {}).get("error", ""))
    return match.group(1) if match else ""


def splice_step(source, answer):
    """A repair that sends only one step: `STEP <n>` and a block `with o.step(n, ...):`. Returns the whole script with that step
    replaced (an agent writes a few lines instead of the whole script), or None when the answer is not in that form."""
    match = re.match(r"\s*STEP\s+(\d+)\b", answer or "")
    if not match:
        return None
    blocks = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)```", answer, re.S)
    block = blocks[-1].strip("\n") if blocks else ""
    node = _step_block(source, int(match.group(1)))
    mine = _step_block(block, int(match.group(1))) if block else None
    if node is None or mine is None:
        return None
    lines = source.splitlines()
    new = [" " * node.col_offset + line if line.strip() else line for line in block.splitlines()]
    return "\n".join(lines[:node.lineno - 1] + new + lines[node.end_lineno:]) + "\n"


def extract_extend_patch(answer):
    """Parse an in-place evidence/check extension: `EXTEND <n>` followed by a Python code block.
    Returns (step_number, extra_code) or None."""
    match = re.match(r"\s*EXTEND\s+(\d+)\b", answer or "")
    if not match:
        return None
    blocks = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)```", answer, re.S)
    code = blocks[-1].strip("\n") if blocks else ""
    if not code:
        return None
    return int(match.group(1)), code


def splice_extend_step(source, answer):
    """Append `EXTEND <n>` statements to the end of `with o.step(n, ...):` without touching earlier steps.
    Returns (patched_full_source, step_n, extra_code) or (None, None, None)."""
    parsed = extract_extend_patch(answer)
    if not parsed:
        return None, None, None
    step_n, extra_code = parsed
    node = _step_block(source, step_n)
    if node is None:
        return None, None, None
    lines = source.splitlines()
    body_indent = " " * (node.body[0].col_offset if node.body else node.col_offset + 4)
    appended = [body_indent + line if line.strip() else "" for line in extra_code.splitlines()]
    patched = "\n".join(lines[:node.end_lineno] + appended + lines[node.end_lineno:]) + "\n"
    return patched, step_n, extra_code


def _step_block(source, step):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    return next((node for node in ast.walk(tree)
                 if isinstance(node, ast.With) and _step_no(node) == step), None)


def _observe_in_step(source, step):
    block = _step_block(source, step)
    return bool(block) and any(ast.unparse(call.func) == "o.observe" for call in _direct_calls(block.body))


def _direct_calls(body):
    for stmt in body:
        if isinstance(stmt, (ast.Expr, ast.Assign, ast.AnnAssign)) and isinstance(stmt.value, ast.Call):
            yield stmt.value


def _click_target(call):
    method = ast.unparse(call.func)
    if method not in {"o.click", "o.explore_click"}:
        return None, None
    params = ("name", "label") if method == "o.click" else ("label",)
    args = dict(zip(params, call.args))
    args.update((kw.arg, kw.value) for kw in call.keywords)
    for param in params:
        value = getattr(args.get(param), "value", None)
        if isinstance(value, str) and value:
            return param, value
    return None, None


def _retries_hidden_control(source, step, name):
    """True when the repaired failed step still targets the control whose live condition hid it."""
    block = _step_block(source, step) if name else None
    if not block:
        return False
    for call in ast.walk(block):
        if not isinstance(call, ast.Call):
            continue
        _, target = _click_target(call)
        if target == name:
            return True
    return False


def repeats_hidden_control(source, step, result):
    """The repaired step still clicks the control the live page just reported hidden. Any other repair is allowed to run: a wrong
    guess costs one 20-second run, while demanding o.observe() from a repair that already uses the right control cost three turns
    and the case (O19-B11, 2026-12-10)."""
    return _retries_hidden_control(source, step, _hidden_button_name(result))


def _compatible_browser_repair(source, step, result):
    if not _observe_in_step(source, step) or _retries_hidden_control(source, step, _hidden_button_name(result)):
        return False
    controls = (result.get("inspection", {}).get("page") or {}).get("controls")
    observed = False
    # Validate only a click on the observed screen. Navigation and other UI actions may reveal controls.
    for call in _direct_calls(_step_block(source, step).body):
        method = ast.unparse(call.func)
        if method == "o.observe":
            observed = True
        elif method in {"o.click", "o.explore_click"}:
            kind, target = _click_target(call)
            return observed and (not controls or not target or kind == "name" and "." in target or any(
                str(c.get(kind, "")).casefold() == target.casefold() and not c.get("disabled") for c in controls))
        elif method.startswith("o.") and not method.startswith("o.expect_"):
            return True
    return True


def _generates_file(source, name):
    """Check the fixture is generated in test() before the steps start."""
    try:
        preparation = units(source)[0][1]
    except (OqaError, SyntaxError):
        return False
    for call in _direct_calls(preparation):
        if ast.unparse(call.func) != "data.file":
            continue
        kwargs = {kw.arg: kw.value for kw in call.keywords}
        filename = getattr(call.args[0] if call.args else kwargs.get("name"), "value", None)
        if not isinstance(filename, str) or Path(filename).name != Path(name).name:
            continue
        content = kwargs.get("rows") if Path(name).suffix.lower() == ".xlsx" and "rows" in kwargs else kwargs.get("text")
        if content is not None and getattr(content, "value", True) is not None:
            return True
    return False


READ_ONLY_CHECKS = {"expect_field", "expect_text", "expect_notification", "expect_count",
                    "expect_rows", "expect_line", "expect_absent", "expect_visible", "expect_form",
                    "expect_page", "expect_groups", "expect_attachments"}


# Commands that change nothing in the database: the browser can go back to where the step started and the repaired step
# runs again on the records earlier steps made. Anything else (save, buttons, dialogs, creation) may have persisted.
KEEP_DB = {"o.open", "o.new", "o.back", "o.menu", "o.observe", "o.where", "o.form.set", "o.form.value", "o.form.values",
           "o.form.record_id", "o.form.first_choice", "o.form.fill_required", "o.form.smart_buttons", "o.form.smart_open",
           "o.form.open_related", "o.form.lines.add", "o.form.lines.set", "o.form.lines.remove", "o.form.lines.reorder",
           "o.form.lines.open", "o.form.lines.rows", "o.form.lines.cards", "o.form.lines.count", "o.form.discard",
           "o.notebook.open", "o.notebook.tabs", "o.control.breadcrumbs", "o.dialog.text", "o.list.search", "o.list.filter",
           "o.list.clear", "o.list.group", "o.list.group_by", "o.list.switch", "o.list.page", "o.list.page_range",
           "o.list.open_row", "o.list.rows", "o.list.columns"}
NO_CLICK = re.compile(r"not visible here|is not visible|Found 0 |[Nn]o unique|matched 0|Expected one enabled|no choice|"
                      r"ScriptError|not visible on this screen|did not open")


def wrote_on_screen(result):
    """True when a run got past a command that may have saved (a save, a button, a dialog, a creation)."""
    return any(c.get("status") == "ok" and c["name"] not in KEEP_DB and not c["name"].startswith(("o.expect_", "data."))
               for c in (result or {}).get("commands", []))


def nothing_saved(calls, error):
    """True when the failed step's commands, the failing one included, cannot have written to the database."""
    if not calls:
        return False
    *done, failed = calls
    safe = all(c["status"] == "ok" and (c["name"] in KEEP_DB or c["name"].startswith(("o.expect_", "data."))) for c in done)
    last = failed["name"] in KEEP_DB or failed["name"].startswith(("o.expect_", "data.")) or failed["name"] == "o.form.save"
    return safe and (last or bool(NO_CLICK.search(error)))


def can_resume(previous, fixed, step, result=None):
    """Reuse the page only when the failed unit performed checks and the fix preserves its inputs."""
    if any(s.get("n") == step and s.get("start_unsaved") for s in (result or {}).get("steps", [])):
        # Rewind discards the form, including unsaved inputs set by earlier steps.
        return False
    try:
        old, new = units(previous), units(fixed)
        index = next(i for i, (n, _) in enumerate(old) if n == step)
    except (OqaError, SyntaxError, StopIteration):
        return False
    if index == 0 or len(new) <= index or new[index][0] != step:
        return False
    def prefix(parts):
        return [(n, ast.dump(ast.Module(body=body, type_ignores=[]))) for n, body in parts[:index]]

    if prefix(old) != prefix(new) or (result or {}).get("probe_edit"):
        return False
    # A technical button lookup that fails because the button is hidden has made no click.
    # Let the repair inspect and continue on that exact page when the failed step had no earlier write/action.
    calls = [c for c in (result or {}).get("commands", []) if c.get("step") == step]
    if can_restart_lookup(old[index][1], new[index][1], calls):
        return True
    if not _hidden_button_failure(result) and nothing_saved(calls, (result or {}).get("error", "")):
        return True                       # the runner rewinds to where the step started (ui/rewind.py)
    if (result or {}).get("probe_navigation"):
        return False
    hidden_noop = (step > 0 and "Button " in (result or {}).get("error", "")
                   and "not visible here" in (result or {}).get("error", "") and calls
                   and calls[-1].get("name") == "o.click" and calls[-1].get("status") == "error")
    safe = {"o.observe", "o.open", "o.goto_record", "o.back", "o.menu", "o.expect_visible", "o.expect_field",
            "o.expect_text", "o.expect_form", "o.list.search", "o.list.filter", "o.list.group", "o.list.clear",
            "o.form.value", "o.form.record_id"}
    if hidden_noop and all(c.get("name") in safe and c.get("status") == "ok" for c in calls[:-1]):
        if _compatible_browser_repair(fixed, step, result):
            return True
    statements = old[index][1]
    if len(statements) != 1 or not isinstance(statements[0], ast.With) or len(statements[0].items) != 1:
        return False
    block = statements[0]
    context = block.items[0].context_expr
    if len(context.args) > 2 or context.keywords or any(not isinstance(arg, ast.Constant) for arg in context.args):
        return False
    for statement in block.body:
        call = statement.value if isinstance(statement, ast.Expr) else None
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
            return False
        owner = call.func.value
        if not isinstance(owner, ast.Name) or owner.id != "o" or call.func.attr not in READ_ONLY_CHECKS:
            return False
        if any(isinstance(child, ast.Call) and child is not call for child in ast.walk(call)):
            return False
    return True
