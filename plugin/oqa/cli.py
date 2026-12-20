"""oqa command line."""
import argparse
import getpass
import json
import sys
from pathlib import Path

from .run import batch
from . import OqaError, __version__, analyze, paths, session_cmds, store, workbook, workspace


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
    elif a.ws_cmd == "bd":
        from . import bd
        if a.bd_cmd == "add":
            ws_data = workspace.load(a.name)
            roots = list(ws_data.get("bd_roots") or [])
            target = str(Path(a.path).resolve())
            if target not in roots:
                roots.append(target)
            ws_data["bd_roots"] = roots
            workspace.save(a.name, ws_data)
            _print({"ws": a.name, "bd_roots": roots})
        elif a.bd_cmd == "library":
            from .bd import library
            _print(library.register(a.name, a.path, a.map or ()))
        elif a.bd_cmd == "status":
            from .bd import library
            status = bd.status(a.name, profile=a.profile)
            lib = library.for_workspace(a.name)
            if lib:
                status["library"] = lib.info()
            _print(status)
        elif a.bd_cmd == "sync":
            model_map = dict(item.split("=", 1) for item in (a.map or []) if "=" in item)
            _print(bd.sync(a.name, model_map=model_map or None, profile=a.profile, force=a.force))
    return 0


def _rpc(ws, profile, env="main"):
    return batch.rpc_for(workspace.load(ws), env, profile)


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


def cmd_form(a):
    """Dry run of a form with Odoo's own onchange: what shows, what is required and what Odoo warns, after the given values."""
    from .odoo import formplan, sitemap
    rpc = _rpc(a.ws, a.profile)
    screen = sitemap.screen(rpc, a.ws, a.profile, a.xmlid)
    view = (screen.get("views") or {}).get("form")
    if not view:
        raise OqaError(f"{a.xmlid} has no form view for this profile.")
    from .ui.shadow import action_defaults
    steps = [_form_step(option, text) for option, text in a.steps or []]
    _print(formplan.plan(rpc, screen["model"], view, steps, record_id=a.record,
                         context=None if a.record else action_defaults(rpc, a.xmlid)))
    return 0


class _Step(argparse.Action):
    """--set, --add-line and --edit-line share one list, so the steps run in the order they were typed."""
    def __call__(self, parser, namespace, text, option_string=None):
        namespace.steps = [*(getattr(namespace, "steps", None) or []), (option_string, text)]


def _columns(text):
    pairs = [item.partition("=") for item in text.split(",") if item.strip()]
    if not pairs or any(not sep for _, sep, _ in pairs):
        raise OqaError("Columns are written column=value,column=value.")
    return {name.strip(): value.strip() for name, _, value in pairs}


def _form_step(option, text):
    """("--set", "a=v") -> ("a", "v"); ("--add-line", "table:c=v,c=v") -> ("+table", {c: v}); ("--edit-line", "table:1:c=v") -> ("~table:1", {...})."""
    if option == "--set":
        name, sep, value = text.partition("=")
        if not sep or not name.strip():
            raise OqaError("--set takes field=value.")
        return name.strip(), value
    table, _, rest = text.partition(":")
    if option == "--add-line":
        return "+" + table.strip(), _columns(rest)
    index, _, columns = rest.partition(":")
    if not index.strip().isdigit():
        raise OqaError("--edit-line takes table:row:column=value (row 0 is the first).")
    return f"~{table.strip()}:{index.strip()}", _columns(columns)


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
    from urllib.parse import urlencode
    from .web import server
    ws = a.ws
    if a.session:
        sess = store.session(a.session)
        if not sess:
            raise OqaError(f"No session {a.session}")
        ws = ws or sess["ws"]
    query = "?" + urlencode({k: v for k, v in (("ws", ws), ("session", a.session)) if v}) if (ws or a.session) else ""
    srv, url = server.serve(a.port, open_browser=not a.no_browser, query=query)
    _print(f"Dashboard: {url}{query}")
    sys.stdout.flush()
    srv.serve_forever()


def cmd_script(a):
    from .run import case
    from .run.batch import FINAL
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
    verdict = res["verdict"] if res["verdict"] in FINAL else "BLOCKED"
    _print({"verdict": verdict, "error": res["error"], "seconds": res.get("seconds"), "out": str(out),
            "steps": [(s["n"], s["status"], s.get("error", "")[:120]) for s in res["steps"]]})
    return 0 if res["verdict"] == "PASS" else 1


def cmd_inspect(a):
    """Open one screen in a real browser and print its live DOM (fields, widget kinds, editable state, buttons, dialogs). No script."""
    from .run import case
    from .ui import inspect as dom
    out = paths.ws_dir(a.ws) / "manual" / ("inspect-" + paths.run_id())
    live = case.Live(a.ws, a.env, a.profile, out, case="inspect", plan={"steps": []}, headless=not a.headed)
    try:
        o = live.o
        if a.url:
            o.page.goto(a.url if a.url.startswith("http") else o.page.url.split("/odoo")[0].split("/web")[0] + a.url, wait_until="domcontentloaded")
            o._wait_view()
        for step in a.do or []:
            op, _, name = step.partition("=")
            o.free("ui", why="inspect: reach the part of the screen to read", op=op, name=name)
        print(dom.render(dom.snapshot(o, within=a.within, selector=a.selector, html=a.html, limit=a.limit)))
    finally:
        live.close()
    return 0


def cmd_batch(a):
    from .run import batch
    ids = set(a.cases.split(",")) if a.cases else None
    results = batch.run_session(a.session, ids=ids, scripts=a.scripts, env_name=a.env, headless=not a.headed, parallel=a.parallel, enforce_gates=True)
    bad = [k for k, v in results.items() if v["verdict"] != "PASS"]
    _print({"cases": len(results), "pass": len(results) - len(bad), "not_pass": bad})
    return 1 if bad else 0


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
    store.advance_if_idle(a.session, "REPORT", "DONE")
    return 0


def cmd_stop(a):
    batch.stop(a.session, "user")
    _print("Stopped.")
    return 0


def main(argv=None):
    paths.utf8_console()
    from .cli_commands import main as browser_cli, recognizes

    arguments = sys.argv[1:] if argv is None else argv
    if arguments[:1] == ["hybrid"]:
        from .hybrid.cli import main as hybrid_main
        return hybrid_main(arguments[1:])
    if recognizes(arguments):
        return browser_cli(arguments)
    ap = argparse.ArgumentParser(prog="oqa", description="Odoo testcase automation v2")
    ap.epilog = "Browser CLI: oqa -s NAME open --workspace WS; oqa -s NAME snapshot; oqa snapshot --help."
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
    q = s.add_parser("bd", help="manage Basic Design (BD) docs and hashBD sync")
    bs = q.add_subparsers(dest="bd_cmd", required=True)
    b = bs.add_parser("add", help="register a BD directory or file")
    b.add_argument("name")
    b.add_argument("path")
    b = bs.add_parser("library", help="register a shared BD index for briefs and analysis")
    b.add_argument("name")
    b.add_argument("path")
    b.add_argument("--map", action="append", help="Map an indexed document to an Odoo model, e.g. D0036=sh.helpdesk.team")
    b = bs.add_parser("status", help="check hashBD and stale screens")
    b.add_argument("name")
    b.add_argument("--profile", default="admin")
    b = bs.add_parser("sync", help="incrementally build compact BD .md files")
    b.add_argument("name")
    b.add_argument("--profile", default="admin")
    b.add_argument("--force", action="store_true")
    b.add_argument("--map", action="append", help="Map doc ID to model, e.g. D0005=sh.helpdesk.ticket")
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

    p = sub.add_parser("form", help="dry-run a form with Odoo's own onchange (reads only, nothing is saved)")
    s = p.add_subparsers(dest="form_cmd", required=True)
    q = s.add_parser("plan")
    q.add_argument("xmlid", help="the window action that opens the form")
    q.add_argument("--ws", required=True)
    q.add_argument("--profile", default="admin")
    q.add_argument("--set", action=_Step, metavar="FIELD=VALUE", help="a value to enter; steps run in the order typed")
    q.add_argument("--add-line", action=_Step, metavar="TABLE:COL=V,COL=V", help="add a row to a table")
    q.add_argument("--edit-line", action=_Step, metavar="TABLE:ROW:COL=V", help="edit a row of a table (row 0 is the first)")
    q.add_argument("--record", type=int, help="open this saved record instead of a new one")
    p.set_defaults(fn=cmd_form)

    session_cmds.register(sub)

    p = sub.add_parser("status")
    p.add_argument("--session")
    p.add_argument("--ws")
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("dashboard", help="open the dashboard in the browser (free port if 8888 is taken)")
    p.add_argument("--port", type=int, default=8888)
    p.add_argument("--ws")
    p.add_argument("--session", help="open this session directly (its workspace is found for you)")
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

    p = sub.add_parser("inspect", help="open a screen and print its live DOM: fields with widget kind and editable state, buttons, dialogs")
    p.add_argument("--ws", required=True)
    p.add_argument("--env", default="main")
    p.add_argument("--profile", default="admin")
    p.add_argument("--url", help="path such as /odoo/action-315/204, or a full URL (default: the home page)")
    p.add_argument("--do", action="append", help="op=visible text, run before reading (click, hover, ...): --do click=関連 --do click=新規追加")
    p.add_argument("--within", help="a dialog title, tab or block text; default: the open dialog, else the page")
    p.add_argument("--selector", help="a CSS region (investigation only)")
    p.add_argument("--html", type=int, default=0, help="also print this many characters of the region's HTML")
    p.add_argument("--limit", type=int, default=60)
    p.add_argument("--headed", action="store_true")
    p.set_defaults(fn=cmd_inspect)

    p = sub.add_parser("batch", help="run many cases of a session in one browser each (no agent), steps appear on the dashboard live")
    p.add_argument("--session", required=True)
    p.add_argument("--env", default="main")
    p.add_argument("--cases", help="comma separated case ids (default: every selected case that is not PASS)")
    p.add_argument("--scripts", help="folder with <case id>.py (default: the script stored on each case)")
    p.add_argument("--parallel", type=int, default=1, help="browsers at the same time; keep it low on a big data set")
    p.add_argument("--headed", action="store_true")
    p.set_defaults(fn=cmd_batch)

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
    try:
        return a.fn(a) or 0
    except OqaError as e:
        print(f"oqa: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
