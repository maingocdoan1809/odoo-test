"""Rules a script must meet before it is kept (checked by code, PLAN.md §5 and §4b).
Returns a list of problems; empty means the script may be saved."""
import ast
import re

ALLOWED_IMPORTS = {"re", "datetime", "shared"}
WRITE_CALLS = {"create", "create_many", "write", "call", "mail_in"}
READ_RPC_OPS = {"search", "search_read", "search_count", "read", "fields_get"}
VACUOUS_MATCHES = {"", ".*", "^.*$"}


def check(source, *, run_keys=(), observed=(), setup_allowed=None, under_test=(), case_text="", expected_fields=None,
          session_id="", case_id=""):
    """Reject test-specific literals, disallowed script calls and RPC writes outside approved setup."""
    problems = []
    session_clock = session_id.split("-")[1] if session_id.count("-") == 2 else ""
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return [f"Syntax error line {e.lineno}: {e.msg}"]

    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "test"]
    if len(funcs) != 1:
        problems.append("The script must define exactly one `def test(o, data):`.")
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            bad = [n for n in names if n.split(".")[0] not in ALLOWED_IMPORTS]
            if bad:
                problems.append(f"Import {', '.join(bad)} is not allowed: use o and data, or `from shared import ...` for helpers of this session.")

    def in_with(node, name):
        """Walk parents: which `with o.<name>(...)` blocks contain this node."""
        return any(isinstance(p, ast.With) and any(_with_name(i) == name for i in p.items) for p in parents.get(node, []))

    parents = {}

    def walk(node, stack):
        parents[node] = stack
        for child in ast.iter_child_nodes(node):
            walk(child, stack + [node])

    walk(tree, [])
    from . import api_check
    problems.extend(api_check.check(tree))
    steps, setups = [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.With):
            for item in node.items:
                nm = _with_name(item)
                if nm == "step":
                    steps.append(node)
                elif nm == "setup":
                    setups.append(node)
        if isinstance(node, ast.Call):
            fn = node.func
            text = ast.unparse(fn)
            if text in ("time.sleep", "sleep") or text.endswith("wait_for_timeout"):
                problems.append(f"Line {node.lineno}: no fixed waits ({text}); the library waits for Odoo itself.")
            if text.startswith("o.page") or ".locator(" in ast.unparse(node) and text.startswith("o."):
                problems.append(f"Line {node.lineno}: no raw page/locator calls in scripts; use o.form, o.list, o.click, o.expect_*.")
            if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and fn.value.id == "data" and fn.attr in WRITE_CALLS:
                model = node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else None
                op = "create" if fn.attr == "create_many" else (fn.attr if fn.attr != "call" else
                     (node.args[1].value if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) else "call"))
                if fn.attr == "mail_in":
                    model, op = "mail.thread", "message_process"
                if not in_with(node, "setup"):
                    problems.append(f"Line {node.lineno}: data.{fn.attr} outside `with o.setup():` — what the testcase checks is done on the screen.")
                if fn.attr == "call" and op in READ_RPC_OPS:
                    pass  # read-only RPC inside setup is allowed without explicit approval
                else:
                    if fn.attr == "call" and op == "create":
                        problems.append(f"Line {node.lineno}: use data.create({model!r}, key='label', field=value) "
                                        "inside o.setup() for the approved record creation.")
                    if model and ((model, op) in under_test or (model, "*") in under_test):
                        problems.append(f"Line {node.lineno}: {op} on {model} is what the testcase checks: do it on the screen, not over RPC.")
                    if setup_allowed is not None and model and (model, op) not in setup_allowed:
                        problems.append(f"Line {node.lineno}: RPC {op} on {model} was not approved as setup for this case.")
            if text == "o.free":
                action = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "action"), None)
                why = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "why"), None)
                if not (isinstance(action, ast.Constant) and isinstance(action.value, str)):
                    problems.append(f"Line {node.lineno}: o.free needs the action as a literal string, e.g. o.free('goto', why='...', path=...).")
                if not (isinstance(why, ast.Constant) and isinstance(why.value, str) and len(why.value.strip()) >= 8):
                    problems.append(f"Line {node.lineno}: o.free needs why='...' (literal sentence): say why no dedicated o.* method fits.")
            if text == "o.expect_text" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, (int, float, str)):
                shown = str(node.args[0].value)
                if re.fullmatch(r"[\s$€£¥%+\-]*\d[\d\s.,]*[\s$€£¥%]*", shown):
                    problems.append(f"Line {node.lineno}: o.expect_text({shown!r}) also matches any longer number that contains it "
                                    "(180, 2018, a date). Check the amount on its field: o.expect_field(name, equals=...) or "
                                    "o.expect_field(name, matches=r'(?<![\\d.,])18(?:\\.00)?(?![\\d.,])').")
            if text.startswith("o.expect_") or text.startswith("o.debug_data.expect"):
                for kw in node.keywords:
                    if kw.arg == "matches" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str) and kw.value.value.strip() in VACUOUS_MATCHES:
                        problems.append(f"Line {node.lineno}: vacuous assertion {text}(..., matches={kw.value.value!r}) matches almost anything; assert the expected value.")
                    if kw.arg == "contains" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str) and not kw.value.value.strip():
                        problems.append(f"Line {node.lineno}: vacuous assertion {text}(..., contains={kw.value.value!r}) always passes; assert a non-empty expected value.")
            if text in {"o.click", "o.expect_visible", "o.expect_absent"}:
                targets = node.args[:1] + [kw.value for kw in node.keywords if kw.arg in {"name", "button"}]
                for target in targets:
                    value = getattr(target, "value", None)
                    if type(value) is int or isinstance(value, str) and value.isdigit():
                        problems.append(f"Line {node.lineno}: button name {value!r} is a database-specific action id; "
                                        "use the action XML ID the sitemap shows for that button.")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_") and not node.attr.startswith("__") and isinstance(node.value, ast.Name) and node.value.id == "o":
            problems.append(f"Line {node.lineno}: o.{node.attr} is private. Read a custom widget with o.expect_dom(label, selector, equals=...) and take expected values from o.oracle(...).")
        if isinstance(node, ast.Attribute) and node.attr in {"rpc", "_created", "_generated", "_remember_created", "remember_saved_fixture"}:
            problems.append(f"Line {node.lineno}: direct RPC and fixture internals are not allowed; use the documented data methods.")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value
            if re.search(r"/action-\d+|[#&?]action=\d+|[#&?]id=\d+|/odoo/[\w.-]+/\d+", v):
                problems.append(f"Line {node.lineno}: {v!r} has a database-specific id; open screens with o.open('module.xmlid').")
            for k in run_keys:
                if k and k in v:
                    problems.append(f"Line {node.lineno}: {v!r} contains a value of this run ({k}); use data.key(...).")
            if session_id and (session_id in v or (case_id and case_id in v and session_clock and session_clock in v)):
                if v not in case_text:
                    problems.append(f"Line {node.lineno}: {v!r} is tied to the current session. "
                                    "Use data.key('descriptive name') for new records and reuse the variable in searches and checks.")
            for k in observed:
                if k and len(str(k)) >= 4 and str(k) in v:
                    problems.append(f"Line {node.lineno}: {v!r} repeats a value the app showed during the run ({k}); "
                                    "read it in an earlier step (x = o.form.value(...)) and compare with that.")
            if re.fullmatch(r"[A-Z]{1,6}\d{4,}|[A-Z]{2,6}/\d{4}/\d{2,}", v) and (not case_text or v not in case_text):
                problems.append(f"Line {node.lineno}: {v!r} looks like a record number of one run; the next run gets another. "
                                "Read it in an earlier step (x = o.form.value('name')) or use data.key for names.")
            if re.fullmatch(r"AUTO_TEST_\w+", v):
                problems.append(f"Line {node.lineno}: fixed test name {v!r}; use data.key('label').")
    for node in steps:
        body = ast.unparse(node)
        if not re.search(r"\bo\.(expect_\w+|pgadmin\.check)\(", body):
            problems.append(f"Step block at line {node.lineno} has no o.expect_* (or o.pgadmin.check): every step proves its expected result on screen.")
        problems.extend(_overlapping_amounts(node))
        problems.extend(_missing_expected_fields(node, expected_fields or {}))
    if not steps:
        problems.append("No `with o.step(n, ...)` block.")
    for s in setups:
        if steps and s.lineno > steps[0].lineno:
            problems.append(f"Line {s.lineno}: o.setup() must come before step 1.")
    return list(dict.fromkeys(problems))


def check_shared(source):
    """The helper file of a session is free code: only a file that cannot load, or one that waits with sleeps, is a problem."""
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return [f"shared.py syntax error line {e.lineno}: {e.msg}"]
    return [f"shared.py line {n.lineno}: no fixed waits ({ast.unparse(n.func)}); the library waits for Odoo itself."
            for n in ast.walk(tree) if isinstance(n, ast.Call) and (ast.unparse(n.func) in ("time.sleep", "sleep") or ast.unparse(n.func).endswith("wait_for_timeout"))]


def _overlapping_amounts(step):
    """Reject numeric substring checks that can prove each other on the same displayed field."""
    amounts = {}
    for call in ast.walk(step):
        if not isinstance(call, ast.Call) or ast.unparse(call.func) != "o.expect_field":
            continue
        args = dict(zip(("name", "equals", "contains"), call.args))
        args.update((kw.arg, kw.value) for kw in call.keywords)
        field, amount = (getattr(args.get(key), "value", None) for key in ("name", "contains"))
        if isinstance(field, str) and isinstance(amount, str) and re.fullmatch(r"[+-]?\d+(?:[.,]\d+)?", amount):
            amounts.setdefault(field, set()).add(amount)
    return [
        f"Step at line {step.lineno}: numeric contains checks on {field!r} can overlap; "
        "use matches with numeric boundaries or match the label and complete amount."
        for field, values in amounts.items()
        if any(a != b and a in b for a in values for b in values)
    ]


def _missing_expected_fields(step, expected_fields):
    """Reject a step that omits a required technical field (prevents silently substituting a similar field)."""
    if not expected_fields:
        return []
    n = next((item.context_expr.args[0].value for item in step.items
              if _with_name(item) == "step" and item.context_expr.args and isinstance(item.context_expr.args[0], ast.Constant)), None)
    want = expected_fields.get(n) or expected_fields.get(str(n)) or []
    if not want:
        return []
    checked = set()
    for call in ast.walk(step):
        if not isinstance(call, ast.Call):
            continue
        fn = ast.unparse(call.func)
        if fn in {"o.expect_field", "o.expect_field_state", "o.expect_record_data", "o.expect_field_help", "o.expect_tooltip",
                  "o.expect_line", "o.expect_state", "o.expect_options",
                  "o.debug_data.expect", "o.debug_data.expect_help", "o.debug_data.expect_tooltip"}:
            if call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
                checked.add(call.args[0].value)
        if fn in {"o.expect_line", "o.expect_list_row"}:
            checked.update(kw.arg for kw in call.keywords if kw.arg and (fn != "o.expect_line" or kw.arg != "row"))
        if fn.startswith("o.expect_") or fn.startswith("o.debug_data.expect"):
            for kw in call.keywords:
                if kw.arg in {"name", "field"} and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                    checked.add(kw.value.value)
    missing = [f for f in want if f not in checked]
    if not missing:
        return []
    return [f"Step {n} (line {step.lineno}) must check approved field(s) {missing} on the form, record data, or an embedded row "
            "(do not substitute a different field name)."]


def _with_name(item):
    call = item.context_expr
    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) and call.func.value.id == "o":
        return call.func.attr
    return None


def step_numbers(source):
    out = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.With):
            for item in node.items:
                c = item.context_expr
                if _with_name(item) == "step" and c.args and isinstance(c.args[0], ast.Constant):
                    out.append(c.args[0].value)
    return out
