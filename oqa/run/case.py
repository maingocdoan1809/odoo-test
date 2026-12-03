"""Run one case script in its own browser and write result.json. Used live (by the orchestrator, in a subprocess) and for replay/regression.

python -m oqa.run.case --ws W --env main --profile admin --script S.py --out DIR [--case ID] [--plan plan.json] [--headed]"""
import argparse
import json
import os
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


def run(ws, env_name, profile, script, out, *, case="", plan=None, headless=True, run_id=None, files_dir=None):
    """Returns the result dict (also written to out/result.json)."""
    from playwright.sync_api import sync_playwright

    from ..ui.data import Data
    from ..ui.session import VIEWPORT, Odoo

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    plan = plan or {}
    started = time.time()
    source = Path(script).read_text(encoding="utf-8")
    result = {"case": case, "script": str(script), "env": env_name, "profile": profile, "verdict": "ERROR", "error": "", "steps": [],
              "rpc_writes": [], "observed": [], "started": started, "run_id": run_id}
    ws_data = workspace.load(ws)
    e = workspace.env(ws_data, env_name)
    try:
        login, password = workspace.credentials(ws_data, env_name, profile)
        rpc = Rpc(e["url"], e["db"]).login(login, password)
    except OqaError as err:
        result.update(verdict="BLOCKED", error=str(err))
        paths.write_json(out / "result.json", result)
        return result
    screens = {}
    smap = sitemap.load(ws, profile) or {}
    for x in plan.get("screens", []):
        try:
            screens[x] = sitemap.screen(rpc, ws, profile, x) if x not in smap.get("screens", {}) else smap["screens"][x]
        except Exception:
            pass
    with sync_playwright() as pw:
        browser = launch(pw, headless)
        context = browser.new_context(viewport=VIEWPORT, device_scale_factor=1, ignore_https_errors=True,
                                      locale=None)
        context.add_cookies([{"name": c["name"], "value": c["value"], "url": e["url"]} for c in rpc.session_cookie()])
        context.tracing.start(screenshots=True, snapshots=True)
        page = context.new_page()
        page.set_default_timeout(10000)
        o = Odoo(page, rpc, evidence_dir=out / "evidence", case=case,
                 under_test=[tuple(x) for x in plan.get("under_test", [])], sitemap_screens=screens)
        o.pgadmin_config = pgadmin_config(ws_data, env_name)
        data = Data(o, prefix=ws_data.get("test_prefix", "AUTO_TEST_"), case=case, run_id=run_id, files_dir=files_dir, work_dir=out)
        page.goto(e["url"] + "/web", wait_until="domcontentloaded")
        ns = {"__name__": "oqa_case"}
        try:
            exec(compile(source, str(script), "exec"), ns)
            ns["test"](o, data)
            missing = [n for n in plan.get("steps", []) if n not in [s["n"] for s in o.log["steps"]]]
            if missing:
                result.update(verdict="ERROR", error=f"The script skipped approved step(s) {missing}.")
            else:
                result["verdict"] = "PASS"
        except Exception as err:                                    # noqa: BLE001 - the verdict says which kind
            kind = type(err).__name__
            result["verdict"] = VERDICT.get(kind, "ERROR")
            result["error"] = f"{kind}: {err}"
            if result["verdict"] == "ERROR":
                tb = [f for f in traceback.extract_tb(err.__traceback__) if f.filename == str(script)]
                if tb:
                    result["error"] += f" (script line {tb[-1].lineno}: {tb[-1].line})"
                result["diagnosis"] = getattr(err, "diagnosis", None) or o.diagnose()
        finally:
            result.update(steps=o.log["steps"], rpc_writes=o.log["rpc_writes"], observed=sorted(set(o.log["observed"]))[:200],
                          run_keys=list(data._keys.values()), seconds=round(time.time() - started, 1))
            if result["verdict"] != "PASS":
                try:
                    context.tracing.stop(path=str(out / "trace.zip"))
                    result["trace"] = str(out / "trace.zip")
                except Exception:
                    pass
            else:
                context.tracing.stop()
            context.close()
            browser.close()
    for s in result["steps"]:
        s.pop("started", None)
    paths.write_json(out / "result.json", result)
    return result


def main(argv=None):
    paths.utf8_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws", required=True)
    ap.add_argument("--env", default="main")
    ap.add_argument("--profile", default="admin")
    ap.add_argument("--script", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--case", default="")
    ap.add_argument("--plan")
    ap.add_argument("--run-id")
    ap.add_argument("--files")
    ap.add_argument("--headed", action="store_true")
    a = ap.parse_args(argv)
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8")) if a.plan else {}
    res = run(a.ws, a.env, a.profile, a.script, a.out, case=a.case, plan=plan, headless=not a.headed, run_id=a.run_id, files_dir=a.files)
    print(json.dumps({"verdict": res["verdict"], "error": res["error"], "seconds": res.get("seconds")}, ensure_ascii=False))
    sys.exit(0 if res["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    main()
