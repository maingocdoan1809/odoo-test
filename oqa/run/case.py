"""Run a case script in its own browser and write result.json.

Two ways:
- one shot (replay, regression, `oqa script`): run(...) opens a browser, runs every step, closes.
- live (while an agent fixes the script): `python -m oqa.run.case --serve ...` keeps the browser open and reads JSON commands on stdin:
  {"op": "run", "script": PATH, "from": N} runs the script from step N on the page as it is (earlier steps are not repeated,
  `o.setup()` is not repeated, plain assignments before the steps are), {"op": "close"} ends. One JSON line answers each command.

The script is split into units: the statements before step 1 (prelude) and one unit per `with o.step(n)` block, statements between
two steps belonging to the next one. Units share one namespace, so a value read in step 2 is still there when step 3 is re-run."""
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

VERDICT = {"ExpectFailed": "FAIL", "Blocked": "BLOCKED"}


def launch(pw, headless=True):
    """Chromium from Playwright; without it (proxy, offline) the Edge or Chrome already installed."""
    errors = []
    for channel in (None, "msedge", "chrome"):
        try:
            return pw.chromium.launch(headless=headless, channel=channel) if channel else pw.chromium.launch(headless=headless)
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


def _is_setup(stmt):
    return isinstance(stmt, ast.With) and any(
        isinstance(i.context_expr, ast.Call) and isinstance(i.context_expr.func, ast.Attribute) and i.context_expr.func.attr == "setup"
        for i in stmt.items)


def units(source):
    """[(step_no or None for the prelude, [statements])] from the body of `def test(o, data)`."""
    tree = ast.parse(source)
    fn = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "test"), None)
    if fn is None:
        raise OqaError("The script has no `def test(o, data):`.")
    out, pending = [(None, [])], []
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


class Live:
    """One browser for one case, kept between runs of the script."""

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
        self.rpc = Rpc(e["url"], e["db"]).login(login, password)
        screens = {}
        smap = sitemap.load(ws, profile) or {}
        for x in self.plan.get("screens", []):
            try:
                screens[x] = smap.get("screens", {}).get(x) or sitemap.screen(self.rpc, ws, profile, x)
            except Exception:
                pass
        self.pw = sync_playwright().start()
        self.browser = launch(self.pw, headless)
        self.context = self.browser.new_context(viewport=VIEWPORT, device_scale_factor=1, ignore_https_errors=True)
        self.context.add_cookies([{"name": c["name"], "value": c["value"], "url": e["url"]} for c in self.rpc.session_cookie()])
        self.context.tracing.start(screenshots=True, snapshots=True)
        self.page = self.context.new_page()
        self.page.set_default_timeout(10000)
        self.o = Odoo(self.page, self.rpc, evidence_dir=self.out / "evidence", case=case,
                      under_test=[tuple(x) for x in self.plan.get("under_test", [])], sitemap_screens=screens)
        self.o.pgadmin_config = pgadmin_config(ws_data, env_name)
        self.data = Data(self.o, prefix=ws_data.get("test_prefix", "AUTO_TEST_"), case=case, run_id=run_id, files_dir=files_dir, work_dir=self.out)
        self.ns = {"__name__": "oqa_case", "o": self.o, "data": self.data, "re": re, "datetime": datetime}
        self.page.goto(e["url"] + "/web", wait_until="domcontentloaded")
        self.runs = 0

    def run(self, script, start=None):
        """Run the script (all of it, or from step `start` on the current page). Returns the result dict."""
        script = str(script)
        source = Path(script).read_text(encoding="utf-8")
        self.runs += 1
        result = {"case": self.case, "script": script, "env": self.env_name, "profile": self.profile, "verdict": "ERROR", "error": "",
                  "resumed_from": start, "run": self.runs, "run_id": self.data.run_id}
        t0 = time.time()
        try:
            parts = units(source)
            if start is not None:
                self.o.log["steps"] = [s for s in self.o.log["steps"] if s["n"] < start]
            for n, stmts in parts:
                if start is not None and n is not None and n < start:
                    continue
                if start is not None and n is None:
                    stmts = [s for s in stmts if not _is_setup(s)]          # setup data exists already
                exec(compile(ast.Module(body=stmts, type_ignores=[]), script, "exec"), self.ns)
            missing = [n for n in self.plan.get("steps", []) if n not in [s["n"] for s in self.o.log["steps"]]]
            if missing:
                result.update(verdict="ERROR", error=f"The script skipped approved step(s) {missing}.")
            else:
                result["verdict"] = "PASS"
        except Exception as err:                                             # noqa: BLE001 - the verdict says which kind
            kind = type(err).__name__
            result["verdict"] = VERDICT.get(kind, "ERROR")
            result["error"] = f"{kind}: {err}"
            if result["verdict"] == "ERROR":
                tb = [f for f in traceback.extract_tb(err.__traceback__) if f.filename == script]
                if tb:
                    result["error"] += f" (script line {tb[-1].lineno}: {tb[-1].line})"
                result["diagnosis"] = getattr(err, "diagnosis", None) or self.o.diagnose()
        steps = [{k: v for k, v in s.items() if k != "started"} for s in self.o.log["steps"]]
        result.update(steps=steps, rpc_writes=self.o.log["rpc_writes"], observed=sorted(set(self.o.log["observed"]))[:200],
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
    """One shot: every step in a fresh browser. Returns the result dict (also out/result.json)."""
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
    """Live mode: JSON commands on stdin, one JSON answer per line on stdout."""
    try:
        live = Live(a.ws, a.env, a.profile, a.out, case=a.case, plan=plan, headless=not a.headed, run_id=a.run_id, files_dir=a.files)
    except Exception as err:                                                 # noqa: BLE001
        print(json.dumps({"verdict": "BLOCKED", "error": str(err), "steps": []}, ensure_ascii=False), flush=True)
        return
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        cmd = json.loads(line)
        if cmd.get("op") == "close":
            live.close(keep_trace=bool(cmd.get("trace")))
            print(json.dumps({"closed": True}), flush=True)
            return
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
