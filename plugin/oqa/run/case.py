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
from ..ui.location import describe
from .taxonomy import classify
from .script_units import units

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
                 fixture_run=None, fixtures=None, compact_evidence=False, shared_scope=""):
        from playwright.sync_api import sync_playwright

        from ..ui.session import VIEWPORT
        self.out = Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.plan, self.case, self.env_name, self.profile = plan or {}, case, env_name, profile
        self.started = time.time()
        ws_data = workspace.load(ws)
        e = workspace.env(ws_data, env_name)
        login, password = workspace.credentials(ws_data, env_name, profile)
        self.o = None
        self.pw = sync_playwright().start()
        self.browser = self.context = self.page = None
        try:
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
            self._tracing = os.environ.get("OQA_TRACE") == "1"
            if self._tracing:
                self.context.tracing.start(screenshots=not compact_evidence, snapshots=not compact_evidence)
            self.page = self.context.new_page()
            self.page.set_default_timeout(10000)
            if not headless:
                fit_window(self.page)
            self.screens, self._ws_data, self._env, self._compact = {}, ws_data, e, compact_evidence
            self.ws, self._run_id, self._files_dir, self._fixture_run = ws, run_id, files_dir, fixture_run
            self._fixtures, self._shared_scope = fixtures, shared_scope
            self.step_progress = None
            self.bind_case(case, self.plan, self.out)
            self.page.goto(e["url"] + "/web", wait_until="domcontentloaded", timeout=45000)
        except BaseException:
            # A failed start (goto timeout, login error) must stop Playwright, or the next start in this thread says
            # "Sync API inside the asyncio loop" and every later case of the group is BLOCKED.
            self.close()
            raise
        self.runs = 0

    def bind_case(self, case, plan, out):
        """Point the open browser at a new case: fresh step log, evidence folder and data keys, same login and page.
        Lets a group of cases share one Chromium (batch mode) without sharing results."""
        from ..ui.data import Data
        from ..ui.fixtures import FixtureCache
        from ..ui.session import Odoo
        self.out = Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.plan, self.case = plan or {}, case
        for x in self.plan.get("screens", []):
            if x not in self.screens:
                try:
                    self.screens[x] = sitemap.screen(self.rpc, self.ws, self.profile, x)
                except Exception:
                    pass
        self.o = Odoo(self.page, self.rpc, evidence_dir=self.out / "evidence", case=case,
                      under_test=self.plan.get("under_test", []), setup_allowed=self.plan.get("setup_allowed"),
                      sitemap_screens=self.screens, plan=self.plan)
        self.o.compact_evidence = self._compact
        self.o.profile, self.o.ws, self.o.env_name, self.o.pgadmin_config = self.profile, self.ws, self.env_name, pgadmin_config(self._ws_data, self.env_name)
        self.o.shared_scope = getattr(self, "_shared_scope", "")
        self.o.step_progress = self.step_progress
        fixtures = self._fixtures
        self.data = Data(self.o, prefix=self._ws_data.get("test_prefix", "AUTO_TEST_"), case=case, run_id=self._run_id, files_dir=self._files_dir,
                         work_dir=self.out, fixture_run=self._fixture_run, fixtures=FixtureCache(fixtures, self.rpc) if fixtures else None)
        self.ns = {"__name__": "oqa_case", "o": self.o, "data": self.data, "re": re, "datetime": datetime}
        self.o.ui_vocab = self._ws_data.get("ui_vocab")
        self.runs = 0

    def run(self, script):
        from ..ui import vocab

        with vocab.using(self.o.ui_vocab):
            return self._run(script)

    def _run(self, script):
        script = str(script)
        source = Path(script).read_text(encoding="utf-8-sig")
        from ..ui.fixtures import stable_labels
        self.data.stable = stable_labels(source)
        self.runs += 1
        result = {"case": self.case, "script": script, "env": self.env_name, "profile": self.profile, "verdict": "ERROR", "error": "",
                  "run": self.runs, "run_id": self.data.run_id}
        t0 = time.time()
        from .commands import compile_unit, record_commands
        commands = []
        self.ns["_oqa_command"] = record_commands(commands, self.o)
        try:
            parts = units(source)
            if self.plan.get("pgadmin_step"):
                self.o.pgadmin.preflight()
            for n, stmts in parts:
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
            fallback = (getattr(err, "diagnosis", None) or {}).get("fallback") if isinstance(getattr(err, "diagnosis", None), dict) else None
            if fallback or getattr(err, "_oqa_gap", False):
                result["tool_gap"] = fallback or {"call": "", "suggest": []}
            if result["verdict"] in ("ERROR", "NEEDS_SETUP"):
                tb = [f for f in traceback.extract_tb(err.__traceback__) if f.filename == script]
                if tb:
                    result["error"] += f" (script line {tb[-1].lineno}: {tb[-1].line})"
                result["diagnosis"] = getattr(err, "diagnosis", None) or self.o.diagnose()
        result["error_class"] = classify(result)
        steps = [{k: v for k, v in s.items() if k != "started"} for s in self.o.log["steps"]]
        result.update(steps=steps, commands=commands, rpc_writes=self.o.log["rpc_writes"], write_notes=self.o.log.get("write_notes", []), free=self.o.log.get("free", []), findings=self.o.log.get("findings", []),
                      oracle=self.o.log.get("oracle", []), shared=self.o.log.get("shared", []), exclusive=self.o.log.get("exclusive", []),
                      created={m: len(ids) for m, ids in self.data._created.items() if ids}, observed=sorted(set(self.o.log["observed"]))[:200],
                      run_keys=list(self.data._keys.values()), seconds=round(time.time() - t0, 1),
                      total_seconds=round(time.time() - self.started, 1))
        paths.write_json(self.out / "result.json", result)
        return result

    def close(self, keep_trace=False):
        if self.o is not None:
            for cleanup in (self.o.close_public, self.o.control.restore_lang):
                try:
                    cleanup()
                except Exception:
                    pass
        if getattr(self, "_tracing", False) and self.context is not None:
            try:
                if keep_trace:
                    self.context.tracing.stop(path=str(self.out / "trace.zip"))
                else:
                    self.context.tracing.stop()
            except Exception:
                pass
        for closer in (getattr(self.context, "close", None), getattr(self.browser, "close", None), self.pw.stop):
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
    a = ap.parse_args(argv)
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8")) if a.plan else {}
    res = run(a.ws, a.env, a.profile, a.script, a.out, case=a.case, plan=plan, headless=not a.headed, run_id=a.run_id,
              files_dir=a.files, compact_evidence=a.compact_evidence)
    print(json.dumps({"verdict": res["verdict"], "error": res["error"], "seconds": res.get("seconds")}, ensure_ascii=False))
    sys.exit(0 if res["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    main()
