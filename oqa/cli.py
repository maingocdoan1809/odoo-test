"""oqa command line."""
import argparse
import getpass
import json
import sys
from functools import partial
import threading
import time
from pathlib import Path

from . import OqaError, __version__, analyze, flow, paths, store, workbook, workspace


def _print(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str) if not isinstance(obj, str) else obj)


def cmd_doctor(a):
    from . import doctor
    ok = doctor.run(fix=a.fix, ws=a.ws)
    return 0 if ok else 1


def cmd_ws(a):
    if a.ws_cmd == "list":
        _print(workspace.names())
    elif a.ws_cmd == "add":
        data = {"envs": {a.env: {"url": a.url, "db": a.db or ""}}, "profiles": {a.profile: {"login": a.login}}}
        try:
            old = workspace.load(a.name)
            old["envs"].update(data["envs"])
            old["profiles"].update(data["profiles"])
            data = old
        except OqaError:
            pass
        workspace.save(a.name, data)
        pw = a.password or getpass.getpass(f"Password of {a.login} on {a.env}: ")
        workspace.set_secret(workspace.secret_key(a.name, a.env, a.profile), pw)
        _print(f"Workspace {a.name} saved.")
    elif a.ws_cmd == "password":
        key = f"{a.name}/{a.env}/{a.kind or a.profile}"
        workspace.set_secret(key, a.password or getpass.getpass(f"Password for {key}: "))
        _print("Saved.")
    elif a.ws_cmd == "check":
        from .odoo.rpc import Odoo
        ws = workspace.load(a.name)
        for env_name in ws["envs"]:
            e = workspace.env(ws, env_name)
            for prof in ws["profiles"]:
                try:
                    login, pw = workspace.credentials(ws, env_name, prof)
                    o = Odoo(e["url"], e["db"]).login(login, pw)
                    _print(f"OK   {env_name}/{prof}: Odoo {o.server_version()} db {o.db}")
                except OqaError as err:
                    _print(f"FAIL {env_name}/{prof}: {err}")
    return 0


def _rpc(ws, profile, env="main"):
    return flow._rpc(workspace.load(ws), env, profile)


def cmd_sitemap(a):
    from .odoo import meta, sitemap
    if a.sm_cmd == "build":
        data = sitemap.build(_rpc(a.ws, a.profile), a.ws, a.profile)
        _print(f"{len(data['actions'])} actions (Odoo {data['version']}), saved.")
    elif a.sm_cmd == "find":
        data = sitemap.load(a.ws, a.profile) or {}
        for x in sitemap.find(data, a.text):
            print(f"{x['xmlid']} | {x['menu'] or x['name']} | {x['model']}")
    elif a.sm_cmd == "screen":
        print(meta.describe(sitemap.screen(_rpc(a.ws, a.profile), a.ws, a.profile, a.xmlid), set(a.fields or [])))
    return 0


def cmd_run_start(a):
    from .agents import host
    from .odoo import catalog, sitemap
    from .web import server
    ws = workspace.load(a.ws)
    cached = sitemap.load(a.ws, a.profile) or {}
    if a.sitemap or (cached.get("catalog") or {}).get("schema") != catalog.CATALOG_SCHEMA:
        _print("Reading the Odoo map (menus, actions, views)...")
        sitemap.build(_rpc(a.ws, a.profile), a.ws, a.profile)
    sid = store.new_session(a.ws, str(Path(a.file).resolve()), {"profile": a.profile, "refs": [str(Path(r).resolve()) for r in a.refs or []],
                                                               "files_dir": str(Path(a.files).resolve()) if a.files else ""})
    log_dir = flow.session_dir(sid) / "agent"
    cases, how = workbook.read_any(a.file, a.cases, ask=partial(store.ask_agent, sid, host.ask), log_dir=log_dir)
    store.add_cases(sid, cases)
    store.event(sid, "intake", data={"cases": len(cases), "how": how})
    srv, url = server.serve(a.port, open_browser=not a.no_browser)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    link = f"{url}?ws={a.ws}&session={sid}"
    _print({"session": sid, "cases": len(cases), "read_by": how, "dashboard": link,
            "next": "AI is analyzing. Review and confirm on the dashboard; the run starts by itself after that."})
    sys.stdout.flush()
    try:
        analyze.run(sid, log_dir=log_dir)
        store.event(sid, "ready_for_review")
        if a.yes:
            analyze.confirm(sid, analyze.strategy_hash(sid), by="assistant")
            flow.run_session(sid)
        while store.session(sid)["phase"] not in ("DONE", "STOPPED"):
            time.sleep(2)
    except KeyboardInterrupt:
        flow.stop(sid, "interrupted")
    except OqaError as e:
        store.event(sid, "error", data={"error": str(e)})
        _print(f"Stopped: {e}")
        return 1
    _print(status(sid))
    return 0


def status(sid):
    from .run.commands import summarize_commands

    s = store.session(sid)
    cs = store.cases(sid)
    out = {"session": sid, "phase": s["phase"], "report": s["data"].get("report"),
           "commands": summarize_commands(store.events(sid)), "cases": {}}
    for c in cs:
        if c["selected"]:
            out["cases"][c["id"]] = {"verdict": c["verdict"], "status": c["status"], "replay": (c["replay"] or {}).get("status"),
                                     "seconds": round(c["finished"] - c["started"], 1) if c["finished"] and c["started"] else None,
                                     "note": ((c["result"] or {}).get("error") or "")[:160]}
    return out


def cmd_status(a):
    sid = a.session or (store.sessions(a.ws, 1) or [{}])[0].get("id")
    if not sid:
        raise OqaError("No session yet.")
    _print(status(sid))
    return 0


def cmd_dashboard(a):
    from .web import server
    srv, url = server.serve(a.port, open_browser=not a.no_browser)
    _print(f"Dashboard: {url}" + (f"?ws={a.ws}" if a.ws else ""))
    srv.serve_forever()


def cmd_script(a):
    from .run import case, repair
    out = Path(a.out) if a.out else paths.ws_dir(a.ws) / "manual" / paths.run_id()
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8")) if a.plan else {}
    compare = list(dict.fromkeys([a.profile, *(getattr(a, "compare_profile", None) or [])]))
    if len(compare) > 1:
        results = []
        for index, profile in enumerate(compare, 1):
            target = out / f"profile-{index}"
            res = case.run(a.ws, a.env, profile, a.file, target, case=a.case or Path(a.file).stem,
                           plan=plan, headless=not a.headed)
            results.append({"profile": profile, "verdict": res["verdict"], "error": res["error"], "out": str(target)})
        paths.write_json(out / "profiles.json", {"results": results})
        _print({"results": results, "out": str(out)})
        return int(any(result["verdict"] != "PASS" for result in results))
    res = case.run(a.ws, a.env, a.profile, a.file, out, case=a.case or Path(a.file).stem, plan=plan, headless=not a.headed)
    verdict = res["verdict"] if res["verdict"] in repair.FINAL else "BLOCKED"
    _print({"verdict": verdict, "error": res["error"], "seconds": res.get("seconds"), "out": str(out),
            "steps": [(s["n"], s["status"], s.get("error", "")[:120]) for s in res["steps"]]})
    return 0 if res["verdict"] == "PASS" else 1


def cmd_lint(a):
    from .run import lint
    problems = lint.check(Path(a.file).read_text(encoding="utf-8-sig"))
    _print(problems or "OK")
    return 1 if problems else 0


def cmd_regress(a):
    from .run import regress
    res = regress.run(a.ws, a.env, a.jobs, set(a.cases.split(",")) if a.cases else None, headless=not a.headed)
    _print({k: v for k, v in res.items() if k != "results"} | {"not_pass": [r for r in res["results"] if r["verdict"] != "PASS"]})
    return 0 if res["pass"] == res["total"] else 1


def cmd_report(a):
    from . import report
    _print(str(report.write(a.session)))
    return 0


def cmd_stop(a):
    flow.stop(a.session, "user")
    _print("Stopped.")
    return 0


def main(argv=None):
    paths.utf8_console()
    ap = argparse.ArgumentParser(prog="oqa", description="Odoo testcase automation v2")
    ap.add_argument("--version", action="version", version=f"oqa {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("doctor", help="check and fix the environment")
    p.add_argument("--fix", action="store_true")
    p.add_argument("--ws")
    p.set_defaults(fn=cmd_doctor)

    p = sub.add_parser("ws", help="workspaces")
    s = p.add_subparsers(dest="ws_cmd", required=True)
    s.add_parser("list")
    q = s.add_parser("add")
    q.add_argument("name")
    q.add_argument("--url", required=True)
    q.add_argument("--db")
    q.add_argument("--login", required=True)
    q.add_argument("--password")
    q.add_argument("--profile", default="admin")
    q.add_argument("--env", default="main")
    q = s.add_parser("password")
    q.add_argument("name")
    q.add_argument("--env", default="main")
    q.add_argument("--profile", default="admin")
    q.add_argument("--kind", choices=["pgadmin", "pgadmin-db"])
    q.add_argument("--password")
    q = s.add_parser("check")
    q.add_argument("name")
    p.set_defaults(fn=cmd_ws)

    p = sub.add_parser("sitemap", help="the Odoo map of a workspace")
    s = p.add_subparsers(dest="sm_cmd", required=True)
    for name in ("build", "find", "screen"):
        q = s.add_parser(name)
        q.add_argument("--ws", required=True)
        q.add_argument("--profile", default="admin")
        if name == "find":
            q.add_argument("text")
        if name == "screen":
            q.add_argument("xmlid")
            q.add_argument("--fields", nargs="*")
    p.set_defaults(fn=cmd_sitemap)

    p = sub.add_parser("run", help="run a workbook")
    s = p.add_subparsers(dest="run_cmd", required=True)
    q = s.add_parser("start")
    q.add_argument("--file", required=True)
    q.add_argument("--ws", required=True)
    q.add_argument("--cases", help="IDs (AL01,AL03) or cell ranges (Sheet!A5:R9)")
    q.add_argument("--refs", nargs="*", help="BD / reference documents")
    q.add_argument("--files", help="folder with the files cases need (imports)")
    q.add_argument("--profile", default="admin")
    q.add_argument("--port", type=int, default=0)
    q.add_argument("--no-browser", action="store_true")
    q.add_argument("--sitemap", action="store_true", help="rebuild the Odoo map first")
    q.add_argument("--yes", action="store_true", help="confirm the analysis without review (owner's own machine only)")
    p.set_defaults(fn=cmd_run_start)

    p = sub.add_parser("status")
    p.add_argument("--session")
    p.add_argument("--ws")
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("dashboard")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--ws")
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(fn=cmd_dashboard)

    p = sub.add_parser("script", help="run one script file")
    p.add_argument("file")
    p.add_argument("--ws", required=True)
    p.add_argument("--env", default="main")
    p.add_argument("--profile", default="admin")
    p.add_argument("--compare-profile", action="append", help="Run this script in a separate browser for another profile.")
    p.add_argument("--case")
    p.add_argument("--plan")
    p.add_argument("--out")
    p.add_argument("--headed", action="store_true")
    p.set_defaults(fn=cmd_script)

    p = sub.add_parser("lint", help="check a script against the rules")
    p.add_argument("file")
    p.set_defaults(fn=cmd_lint)

    p = sub.add_parser("regress", help="run saved scripts on an environment")
    p.add_argument("--ws", required=True)
    p.add_argument("--env", default="main")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--cases")
    p.add_argument("--headed", action="store_true")
    p.set_defaults(fn=cmd_regress)

    p = sub.add_parser("report")
    p.add_argument("--session", required=True)
    p.set_defaults(fn=cmd_report)

    p = sub.add_parser("stop")
    p.add_argument("--session", required=True)
    p.set_defaults(fn=cmd_stop)

    a = ap.parse_args(argv)
    if a.cmd == "run" and a.run_cmd != "start":
        ap.error("unknown run command")
    try:
        return a.fn(a) or 0
    except OqaError as e:
        print(f"oqa: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
