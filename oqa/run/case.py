"""Run a case in its own browser, with optional JSON-lines commands to resume a step."""
import argparse
import ast
import datetime
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

from .. import OqaError, paths, workspace
from ..odoo import sitemap
from ..odoo.rpc import Odoo as Rpc
from ..ui.errors import FileNeeded

VERDICT = {"ExpectFailed": "FAIL", "Blocked": "BLOCKED", "FixtureNeeded": "NEEDS_SETUP", "FileNeeded": "NEEDS_SETUP"}


def launch(pw, headless=True, *, with_channel=False):
    """Chromium from Playwright; without it (proxy, offline) the Edge or Chrome already installed."""
    errors = []
    for channel in (None, "msedge", "chrome"):
        try:
            browser = pw.chromium.launch(headless=headless, channel=channel) if channel else pw.chromium.launch(headless=headless)
            return (browser, channel or "chromium") if with_channel else browser
        except Exception as e:
            errors.append(f"{channel or 'chromium'}: {str(e).splitlines()[0]}")
    raise OqaError("No browser could start: " + " | ".join(errors) + ". Run: oqa doctor --fix")


def pgadmin_config(ws_data, env_name):
    pg = dict((ws_data.get("pgadmin") or {}).get(env_name) or {})
    if not pg.get("url"):
        return None
    pg.setdefault("server", "")
    pg["password"] = workspace.get_secret(f"{ws_data['name']}/{env_name}/pgadmin")
    pg["db_password"] = workspace.get_secret(f"{ws_data['name']}/{env_name}/pgadmin-db")
    pg.setdefault("database", ws_data["envs"][env_name].get("db"))
    return pg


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


def _step_block(source, step):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    return next((node for node in ast.walk(tree)
                 if isinstance(node, ast.With) and _step_no(node) == step), None)


def _observe_in_step(source, step):
    block = _step_block(source, step)
    return bool(block) and any(isinstance(n, ast.Call) and ast.unparse(n.func) == "o.observe" for n in ast.walk(block))


def _retries_hidden_control(source, step, name):
    """True when the repaired failed step still targets the control whose live condition hid it."""
    block = _step_block(source, step) if name else None
    if not block:
        return False
    for call in ast.walk(block):
        if not isinstance(call, ast.Call):
            continue
        if ast.unparse(call.func) not in {"o.click", "o.explore_click", "o.expect_visible", "o.expect_absent"}:
            continue
        target = next((kw.value.value for kw in call.keywords
                       if kw.arg in {"name", "label", "button"} and isinstance(kw.value, ast.Constant)), None)
        if target == name:
            return True
    return False


def _generates_file(source, name=None):
    """True when the script creates the missing input file itself (data.file(<name>, text=...))."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call) or ast.unparse(call.func) != "data.file":
            continue
        if not any(kw.arg == "text" for kw in call.keywords):
            continue
        if name and call.args and isinstance(call.args[0], ast.Constant):
            if Path(str(call.args[0].value)).name != Path(name).name:
                continue
        return True
    return False


READ_ONLY_CHECKS = {"expect_field", "expect_text", "expect_notification", "expect_count",
                    "expect_rows", "expect_line", "expect_absent", "expect_visible", "expect_form"}


def can_resume(previous, fixed, step, result=None):
    """Reuse the page only when the failed unit performed checks and the fix preserves its inputs."""
    try:
        old, new = units(previous), units(fixed)
        index = next(i for i, (n, _) in enumerate(old) if n == step)
    except (OqaError, SyntaxError, StopIteration):
        return False
    if index == 0 or len(new) <= index or new[index][0] != step:
        return False
    def prefix(parts):
        return [(n, ast.dump(ast.Module(body=body, type_ignores=[]))) for n, body in parts[:index]]

    if prefix(old) != prefix(new):
        return False
    # A technical button lookup that fails because the button is hidden has made no click.
    # Let the repair inspect and continue on that exact page when the failed step had no earlier write/action.
    calls = [c for c in (result or {}).get("commands", []) if c.get("step") == step]
    hidden_noop = (step > 0 and "Button " in (result or {}).get("error", "")
                   and "not visible here" in (result or {}).get("error", "") and calls
                   and calls[-1].get("name") == "o.click" and calls[-1].get("status") == "error")
    safe = {"o.observe", "o.open", "o.goto_record", "o.back", "o.menu", "o.expect_visible", "o.expect_field",
            "o.expect_text", "o.expect_form", "o.list.search", "o.list.filter", "o.list.group", "o.list.clear",
            "o.form.value", "o.form.record_id", "o.form.set"}
    if hidden_noop and all(c.get("name") in safe and c.get("status") == "ok" for c in calls[:-1]):
        hidden = _hidden_button_name(result)
        if _observe_in_step(fixed, step) and not _retries_hidden_control(fixed, step, hidden):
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


class Live:
    def __init__(self, ws, env_name, profile, out, *, case="", plan=None, headless=True, run_id=None, files_dir=None):
        from playwright.sync_api import sync_playwright

        from ..ui.data import Data
        from ..ui.session import VIEWPORT, Odoo
        self.out = Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.plan, self.case, self.env_name, self.profile = plan or {}, case, env_name, profile
        self.started = time.time()
        ws_data = workspace.load(ws)
        e = workspace.env(ws_data, env_name)
        login, password = workspace.credentials(ws_data, env_name, profile)
        self.pw = sync_playwright().start()
        self.browser = launch(self.pw, headless)
        self.context = self.browser.new_context(viewport=VIEWPORT, device_scale_factor=1, ignore_https_errors=True)
        self.rpc = Rpc(e["url"], e["db"], browser_request=self.context.request)
        try:
            self.rpc.login(login, password)
        except Exception:
            self.close()
            raise
        screens = {}
        for x in self.plan.get("screens", []):
            try:
                screens[x] = sitemap.screen(self.rpc, ws, profile, x)
            except Exception:
                pass
        self.context.tracing.start(screenshots=True, snapshots=True)
        self.page = self.context.new_page()
        self.page.set_default_timeout(10000)
        self.o = Odoo(self.page, self.rpc, evidence_dir=self.out / "evidence", case=case,
                      under_test=self.plan.get("under_test", []), setup_allowed=self.plan.get("setup_allowed"),
                      sitemap_screens=screens)
        self.o.pgadmin_config = pgadmin_config(ws_data, env_name)
        self.data = Data(self.o, prefix=ws_data.get("test_prefix", "AUTO_TEST_"), case=case, run_id=run_id, files_dir=files_dir, work_dir=self.out)
        self.ns = {"__name__": "oqa_case", "o": self.o, "data": self.data, "re": re, "datetime": datetime}
        self.page.goto(e["url"] + "/web", wait_until="domcontentloaded", timeout=45000)
        self.runs = 0

    def run(self, script, start=None):
        script = str(script)
        source = Path(script).read_text(encoding="utf-8-sig")
        self.runs += 1
        result = {"case": self.case, "script": script, "env": self.env_name, "profile": self.profile, "verdict": "ERROR", "error": "",
                  "resumed_from": start, "run": self.runs, "run_id": self.data.run_id}
        t0 = time.time()
        from .commands import compile_unit, record_commands
        commands = []
        self.ns["_oqa_command"] = record_commands(commands)
        try:
            parts = units(source)
            if start is not None:
                self.o.log["steps"] = [s for s in self.o.log["steps"] if s["n"] < start]
            for n, stmts in parts:
                if start is not None and (n is None or n < start):
                    continue
                exec(compile_unit(stmts, script), self.ns)
            missing = [n for n in self.plan.get("steps", []) if n not in [s["n"] for s in self.o.log["steps"]]]
            if missing:
                result.update(verdict="ERROR", error=f"The script skipped approved step(s) {missing}.")
            else:
                result["verdict"] = "PASS"
        except Exception as err:                                             # noqa: BLE001 - the verdict says which kind
            kind = type(err).__name__
            result["verdict"] = VERDICT.get(kind, "ERROR")
            result["error"] = f"{kind}: {err}"
            if result["verdict"] in ("ERROR", "NEEDS_SETUP"):
                tb = [f for f in traceback.extract_tb(err.__traceback__) if f.filename == script]
                if tb:
                    result["error"] += f" (script line {tb[-1].lineno}: {tb[-1].line})"
                result["diagnosis"] = getattr(err, "diagnosis", None) or self.o.diagnose()
        steps = [{k: v for k, v in s.items() if k != "started"} for s in self.o.log["steps"]]
        result.update(steps=steps, commands=commands, rpc_writes=self.o.log["rpc_writes"], observed=sorted(set(self.o.log["observed"]))[:200],
                      run_keys=list(self.data._keys.values()), seconds=round(time.time() - t0, 1),
                      total_seconds=round(time.time() - self.started, 1))
        paths.write_json(self.out / "result.json", result)
        return result

    def close(self, keep_trace=False):
        try:
            if keep_trace:
                self.context.tracing.stop(path=str(self.out / "trace.zip"))
            else:
                self.context.tracing.stop()
        except Exception:
            pass
        for closer in (self.context.close, self.browser.close, self.pw.stop):
            try:
                closer()
            except Exception:
                pass


def run(ws, env_name, profile, script, out, *, case="", plan=None, headless=True, run_id=None, files_dir=None):
    out = Path(out)
    try:
        live = Live(ws, env_name, profile, out, case=case, plan=plan, headless=headless, run_id=run_id, files_dir=files_dir)
    except OqaError as err:
        result = {"case": case, "script": str(script), "verdict": "BLOCKED", "error": str(err), "steps": []}
        paths.write_json(out / "result.json", result)
        return result
    result = live.run(script)
    live.close(keep_trace=result["verdict"] != "PASS")
    if result["verdict"] != "PASS":
        result["trace"] = str(out / "trace.zip")
        paths.write_json(out / "result.json", result)
    return result


def serve(a, plan):
    try:
        live = Live(a.ws, a.env, a.profile, a.out, case=a.case, plan=plan, headless=not a.headed, run_id=a.run_id, files_dir=a.files)
    except Exception as err:
        verdict = "BLOCKED" if isinstance(err, OqaError) else "ERROR"
        print(json.dumps({"verdict": verdict, "error": str(err), "steps": []}, ensure_ascii=False), flush=True)
        return
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        cmd = json.loads(line)
        if cmd.get("op") == "close":
            live.close(keep_trace=bool(cmd.get("trace")))
            print(json.dumps({"closed": True}), flush=True)
            return
        if cmd.get("op") == "inspect":
            snapshot = live.o.diagnose()
            try:
                snapshot["accessibility"] = live.page.locator("body").aria_snapshot(timeout=1000)[:9000]
            except Exception:
                pass
            res = {"page": snapshot} if set(snapshot) != {"error"} else {"unavailable": snapshot["error"]}
        else:
            res = live.run(cmd["script"], cmd.get("from"))
        print(json.dumps(res, ensure_ascii=False, default=str), flush=True)
    live.close()


def main(argv=None):
    paths.utf8_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws", required=True)
    ap.add_argument("--env", default="main")
    ap.add_argument("--profile", default="admin")
    ap.add_argument("--script")
    ap.add_argument("--out", required=True)
    ap.add_argument("--case", default="")
    ap.add_argument("--plan")
    ap.add_argument("--run-id")
    ap.add_argument("--files")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--serve", action="store_true")
    a = ap.parse_args(argv)
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8")) if a.plan else {}
    if a.serve:
        return serve(a, plan)
    res = run(a.ws, a.env, a.profile, a.script, a.out, case=a.case, plan=plan, headless=not a.headed, run_id=a.run_id, files_dir=a.files)
    print(json.dumps({"verdict": res["verdict"], "error": res["error"], "seconds": res.get("seconds")}, ensure_ascii=False))
    sys.exit(0 if res["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    main()
