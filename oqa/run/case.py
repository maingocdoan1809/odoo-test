"""Run a case in its own browser, with optional JSON-lines commands to resume a step."""
import argparse
import datetime
import json
import os
import re
import sys
import time
import traceback
from contextlib import suppress
from pathlib import Path

from .. import OqaError, paths, workspace
from ..odoo import sitemap
from ..odoo.rpc import Odoo as Rpc
from ..ui.errors import Blocked, FileNeeded, ProductDefect
from .inspection import capture
from .probe import apply as probe_browser
from ..ui.location import describe
from .taxonomy import classify
from .script_units import (READ_ONLY_CHECKS, _compatible_browser_repair, _direct_calls, _generates_file,  # noqa: F401
                           _hidden_button_failure, _hidden_button_name, _missing_file, _observe_in_step, _step_block,
                           _step_no, can_resume, units)

VERDICT = {"ExpectFailed": "FAIL", "Blocked": "BLOCKED", "SettingMissing": "BLOCKED", "FixtureNeeded": "NEEDS_SETUP",
           "FileNeeded": "NEEDS_SETUP", "ProductDefect": "FAIL"}


HEADLESS_ARGS = [
    "--disable-gpu",
    "--disable-extensions",
    "--mute-audio",
    "--no-first-run",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
    "--metrics-recording-only",
]


def launch(pw, headless=True, *, with_channel=False):
    """Chromium from Playwright; without it (proxy, offline) the Edge or Chrome already installed."""
    errors = []
    args = list(HEADLESS_ARGS) if headless else ["--start-maximized"]
    for channel in (None, "msedge", "chrome"):
        options = {"headless": headless, "args": args, **({"channel": channel} if channel else {})}
        try:
            browser = pw.chromium.launch(**options)
            return (browser, channel or "chromium") if with_channel else browser
        except Exception as e:
            errors.append(f"{channel or 'chromium'}: {str(e).splitlines()[0]}")
    raise OqaError("No browser could start: " + " | ".join(errors) + ". Run: oqa doctor --fix")


def fit_window(page):
    """Pin the viewport to what the maximised window really shows (the library reads page.viewport_size)."""
    page.wait_for_timeout(300)
    with suppress(Exception):
        width, height = page.evaluate("[innerWidth, innerHeight]")
        page.set_viewport_size({"width": max(int(width), 800), "height": max(int(height), 500)})


def pgadmin_config(ws_data, env_name):
    pg = dict((ws_data.get("pgadmin") or {}).get(env_name) or {})
    if not pg.get("url"):
        return None
    pg.setdefault("server", "")
    pg["password"] = workspace.get_secret(f"{ws_data['name']}/{env_name}/pgadmin")
    pg["db_password"] = workspace.get_secret(f"{ws_data['name']}/{env_name}/pgadmin-db")
    pg.setdefault("database", ws_data["envs"][env_name].get("db"))
    return pg


class Live:
    def __init__(self, ws, env_name, profile, out, *, case="", plan=None, headless=True, run_id=None, files_dir=None,
                 fixture_run=None, fixtures=None, compact_evidence=False):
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
        self.o = None
        self.pw = sync_playwright().start()
        self.browser = launch(self.pw, headless)
        # Headless: the fixed 1920x1080 of every recorded run. Headed (a person watches a replay): the window the person has, as big
        # as the screen allows, so nothing is cut off whatever the screen's size, ratio or Windows scaling.
        self.context = self.browser.new_context(**({"viewport": VIEWPORT, "device_scale_factor": 1} if headless else {"no_viewport": True}),
                                                ignore_https_errors=True)
        self.rpc = Rpc(e["url"], e["db"], browser_request=self.context.request)
        try:
            self.rpc.login(login, password)
        except Exception as err:
            self.close()
            raise OqaError(f"Cannot connect to Odoo ({e['url']}): {err}") from err
        screens = {}
        for x in self.plan.get("screens", []):
            try:
                screens[x] = sitemap.screen(self.rpc, ws, profile, x)
            except Exception:
                pass
        self._tracing = os.environ.get("OQA_TRACE") == "1"
        if self._tracing:
            self.context.tracing.start(screenshots=not compact_evidence, snapshots=not compact_evidence)
        self.page = self.context.new_page()
        self.page.set_default_timeout(10000)
        if not headless:
            fit_window(self.page)
        self.o = Odoo(self.page, self.rpc, evidence_dir=self.out / "evidence", case=case,
                      under_test=self.plan.get("under_test", []), setup_allowed=self.plan.get("setup_allowed"),
                      sitemap_screens=screens, plan=self.plan)
        self.o.compact_evidence = compact_evidence
        self.o.profile, self.o.ws, self.o.env_name, self.o.pgadmin_config = profile, ws, env_name, pgadmin_config(ws_data, env_name)
        from ..ui.fixtures import FixtureCache
        self.data = Data(self.o, prefix=ws_data.get("test_prefix", "AUTO_TEST_"), case=case, run_id=run_id, files_dir=files_dir,
                         work_dir=self.out, fixture_run=fixture_run, fixtures=FixtureCache(fixtures, self.rpc) if fixtures else None)
        self.ns = {"__name__": "oqa_case", "o": self.o, "data": self.data, "re": re, "datetime": datetime}
        self.page.goto(e["url"] + "/web", wait_until="domcontentloaded", timeout=45000)
        self.runs = 0

    def run(self, script, start=None):
        script = str(script)
        source = Path(script).read_text(encoding="utf-8-sig")
        from ..ui.fixtures import stable_labels
        self.data.stable = stable_labels(source)
        self.runs += 1
        result = {"case": self.case, "script": script, "env": self.env_name, "profile": self.profile, "verdict": "ERROR", "error": "",
                  "resumed_from": start, "run": self.runs, "run_id": self.data.run_id}
        t0 = time.time()
        from .commands import compile_unit, record_commands
        commands = []
        self.ns["_oqa_command"] = record_commands(commands, self.o)
        try:
            parts = units(source)
            if start is None and self.plan.get("pgadmin_step"):
                self.o.pgadmin.preflight()
            if start is not None:
                from ..ui.rewind import rewind
                self.o.close_public()
                origin = next((s.get("start_url") for s in self.o.log["steps"] if s["n"] == start), None)
                result["rewound_to"] = describe(rewind(self.o, origin))
                for old_step in self.o.log["steps"]:
                    if old_step["n"] >= start:
                        for ev in old_step.get("evidence", []):
                            Path(ev["path"]).unlink(missing_ok=True)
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
            if isinstance(err, ProductDefect):
                result["product_proof"] = err.proof
            if isinstance(err, Blocked) and err.dependency:
                step = next((s["n"] for s in reversed(self.o.log["steps"]) if s["status"] == "BLOCKED"), self.plan.get("pgadmin_step"))
                result.update(dependency=err.dependency, blocked_step=step)
            if result["verdict"] in ("ERROR", "NEEDS_SETUP"):
                tb = [f for f in traceback.extract_tb(err.__traceback__) if f.filename == script]
                if tb:
                    result["error"] += f" (script line {tb[-1].lineno}: {tb[-1].line})"
                result["diagnosis"] = getattr(err, "diagnosis", None) or self.o.diagnose()
        result["error_class"] = classify(result)
        steps = [{k: v for k, v in s.items() if k != "started"} for s in self.o.log["steps"]]
        result.update(steps=steps, commands=commands, rpc_writes=self.o.log["rpc_writes"], free=self.o.log.get("free", []), findings=self.o.log.get("findings", []), observed=sorted(set(self.o.log["observed"]))[:200],
                      run_keys=list(self.data._keys.values()), seconds=round(time.time() - t0, 1),
                      total_seconds=round(time.time() - self.started, 1))
        paths.write_json(self.out / "result.json", result)
        return result

    def extend_step(self, step_n, extra_code):
        """Execute additional capture/check commands on the already-open browser and append them to step `step_n`."""
        target = next((s for s in self.o.log["steps"] if s["n"] == step_n), None)
        if target is None:
            target = {"n": step_n, "title": f"Step {step_n} (extended)", "status": "PASS", "checks": [], "evidence": [], "at": describe(self.o.where())}
            self.o.log["steps"].append(target)
        prev = self.o.current
        self.o.current = target
        try:
            exec(compile(extra_code, f"<extend step {step_n}>", "exec"), self.ns, self.ns)
            return {"ok": True, "step": step_n, "checks": list(target.get("checks", [])), "evidence": list(target.get("evidence", []))}
        except Exception as err:
            return {"ok": False, "step": step_n, "error": str(err), "error_type": type(err).__name__}
        finally:
            self.o.current = prev

    def close(self, keep_trace=False):
        if self.o is not None:
            for cleanup in (self.o.close_public, self.o.control.restore_lang):
                try:
                    cleanup()
                except Exception:
                    pass
        if getattr(self, "_tracing", False):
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


def prune_stale_evidence(case_root, result):
    """Delete old failed/retry PNG screenshots under `case_root` not referenced by the final `result`."""
    keep = {Path(ev["path"]).resolve() for s in (result or {}).get("steps", []) for ev in s.get("evidence", []) if ev.get("path")}
    root = Path(case_root)
    if not root.is_dir():
        return 0
    removed = 0
    for png in root.rglob("evidence/*.png"):
        if png.resolve() not in keep:
            try:
                png.unlink()
                removed += 1
            except OSError:
                pass
    return removed


def run(ws, env_name, profile, script, out, *, case="", plan=None, headless=True, run_id=None, files_dir=None,
        compact_evidence=False):
    out = Path(out)
    try:
        live = Live(ws, env_name, profile, out, case=case, plan=plan, headless=headless, run_id=run_id, files_dir=files_dir,
                    compact_evidence=compact_evidence)
    except OqaError as err:
        result = {"case": case, "script": str(script), "verdict": "BLOCKED", "error": str(err), "steps": []}
        paths.write_json(out / "result.json", result)
        return result
    result = live.run(script)
    live.close(keep_trace=result["verdict"] != "PASS")
    if result["verdict"] != "PASS" and (out / "trace.zip").is_file():
        result["trace"] = str(out / "trace.zip")
        paths.write_json(out / "result.json", result)
    return result

def serve(a, plan):
    protocol, sys.stdout = sys.stdout, sys.stderr      # a print in a script goes to stderr; stdout carries only the JSON lines
    try:
        live = Live(a.ws, a.env, a.profile, a.out, case=a.case, plan=plan, headless=not a.headed, run_id=a.run_id, files_dir=a.files,
                    fixture_run=a.fixture_run, fixtures=a.fixtures)
    except Exception as err:
        verdict = "BLOCKED" if isinstance(err, OqaError) else "ERROR"
        print(json.dumps({"verdict": verdict, "error": str(err), "steps": []}, ensure_ascii=False), file=protocol, flush=True)
        return

    def send(message):
        print(json.dumps(message, ensure_ascii=False, default=str), file=protocol, flush=True)

    live.o.step_progress = lambda record: send({"progress": record})
    send({"ready": True})
    closed = False
    try:
        for line in sys.stdin:
            cmd = json.loads(line)
            if cmd.get("op") == "close":
                live.close(keep_trace=bool(cmd.get("trace")))
                closed = True
                send({"closed": True})
                return
            if cmd.get("op") == "probe":
                res = probe_browser(live, cmd["command"], int(cmd["sequence"]))
            elif cmd.get("op") == "exec":
                from .code_mode import run_snippet
                res = run_snippet(live, cmd["code"])
            elif cmd.get("op") == "extend":
                res = live.extend_step(int(cmd["step"]), cmd["code"])
            else:
                res = capture(live) if cmd.get("op") == "inspect" else live.run(cmd["script"], cmd.get("from"))
            send(res)
    finally:
        if not closed:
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
    ap.add_argument("--fixture-run")
    ap.add_argument("--fixtures")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--compact-evidence", action="store_true")
    ap.add_argument("--serve", action="store_true")
    a = ap.parse_args(argv)
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8")) if a.plan else {}
    if a.serve:
        return serve(a, plan)
    res = run(a.ws, a.env, a.profile, a.script, a.out, case=a.case, plan=plan, headless=not a.headed, run_id=a.run_id,
              files_dir=a.files, compact_evidence=a.compact_evidence)
    print(json.dumps({"verdict": res["verdict"], "error": res["error"], "seconds": res.get("seconds")}, ensure_ascii=False))
    sys.exit(0 if res["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    main()
