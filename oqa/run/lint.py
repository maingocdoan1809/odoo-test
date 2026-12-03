"""Rules a script must meet before it is kept (checked by code, PLAN.md §5 and §4b).
Returns a list of problems; empty means the script may be saved."""
import ast
import re

ALLOWED_IMPORTS = {"re", "datetime"}
WRITE_CALLS = {"create", "create_many", "write", "call"}


def check(source, *, run_keys=(), observed=(), setup_allowed=None, under_test=()):
    """
    run_keys: values that belong to one run (keys, ids) and must not appear literally.
    observed: values the app showed during the run (e.g. 'TMR00008250'): never an expectation.
    setup_allowed: {(model, op)} approved for RPC setup; None = do not check the list.
    under_test: {(model, op)} the testcase checks: never over RPC.
    """
    problems = []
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
                problems.append(f"Import {', '.join(bad)} is not allowed: use only o and data.")

    def in_with(node, name):
        """Walk parents: which `with o.<name>(...)` blocks contain this node."""
        return any(isinstance(p, ast.With) and any(_with_name(i) == name for i in p.items) for p in parents.get(node, []))

    parents = {}

    def walk(node, stack):
        parents[node] = stack
        for child in ast.iter_child_nodes(node):
            walk(child, stack + [node])

    walk(tree, [])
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
                if not in_with(node, "setup"):
                    problems.append(f"Line {node.lineno}: data.{fn.attr} outside `with o.setup():` — what the testcase checks is done on the screen.")
                if model and ((model, op) in under_test or (model, "*") in under_test):
                    problems.append(f"Line {node.lineno}: {op} on {model} is what the testcase checks: do it on the screen, not over RPC.")
                if setup_allowed is not None and model and (model, op) not in setup_allowed:
                    problems.append(f"Line {node.lineno}: RPC {op} on {model} was not approved as setup for this case.")
            if isinstance(fn, ast.Attribute) and fn.attr == "rpc":
                problems.append(f"Line {node.lineno}: direct RPC is not allowed in scripts; use data.pick / data.create in setup.")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value
            if re.search(r"/action-\d+|[#&?]action=\d+|[#&?]id=\d+|/odoo/[\w.-]+/\d+", v):
                problems.append(f"Line {node.lineno}: {v!r} has a database-specific id; open screens with o.open('module.xmlid').")
            for k in run_keys:
                if k and k in v:
                    problems.append(f"Line {node.lineno}: {v!r} contains a value of this run ({k}); use data.key(...).")
            for k in observed:
                if k and len(str(k)) >= 4 and str(k) in v:
                    problems.append(f"Line {node.lineno}: {v!r} repeats a value the app showed during the run ({k}); "
                                    "read it in an earlier step (x = o.form.value(...)) and compare with that.")
            if re.fullmatch(r"AUTO_TEST_\w+", v):
                problems.append(f"Line {node.lineno}: fixed test name {v!r}; use data.key('label').")
    for i, node in enumerate(steps, 1):
        body = ast.unparse(node)
        if not re.search(r"\bo\.(expect_\w+|pgadmin\.check)\(", body):
            problems.append(f"Step block at line {node.lineno} has no o.expect_* (or o.pgadmin.check): every step proves its expected result on screen.")
    if not steps:
        problems.append("No `with o.step(n, ...)` block.")
    for s in setups:
        if steps and s.lineno > steps[0].lineno:
            problems.append(f"Line {s.lineno}: o.setup() must come before step 1.")
    return list(dict.fromkeys(problems))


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
