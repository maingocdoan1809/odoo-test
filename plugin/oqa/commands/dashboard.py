"""oqa dashboard: the web shell for the plugin (fixed port 8787), and the commands the agent uses to answer its buttons.

    oqa dashboard                 start it in the background if needed and open it
    oqa dashboard serve           run it in the foreground
    oqa dashboard next [--wait S] the agent takes the next request (analyse, start, repair)
    oqa dashboard note|done|fail  the agent reports on a request
    oqa dashboard status          is it running, is an agent listening, what waits
    oqa dashboard --browser NAME  the old live view of an exploration browser
"""
import json
import sys
import time

from .. import home, session
from ..dashboard import app, inbox
from ..errors import OqaError
from .output import emit

INSTRUCTIONS = {
    "bd": "Run /odoo-test:bd for workspace {workspace}. Check oqa bd status --ws {workspace}, process new, changed and pending sheets. Check every Ref. Report pages, exclusions and open questions with oqa dashboard done {id}.",
    "analyze": "Run /odoo-test:analyze on {file} for workspace {workspace} (the file is already on disk). After the first case and every 5 cases publish all completed cases: oqa analyze progress DRAFT --ws {workspace} --total N. After final submit: oqa dashboard done {id} --result '{{\"analysis\": \"<analysis id>\"}}'.",
    "answer": "The user sent feedback on analysis {analysis} (workspace {workspace}): {answers} answer(s) and {skipped} skipped case(s). Read it all: oqa analyze answers {analysis} --ws {workspace}. Analyse again in one pass. A skipped case gets verdict skip with skip_reason \"Người dùng bỏ qua\". A case whose questions are all answered can become ready: put what the answers say into its steps, precondition and data (quotes still come from the workbook cells). Questions left unanswered stay needs_info. Then oqa analyze submit with the same id, and: oqa dashboard done {id} --result '{{\"analysis\": \"{analysis}\"}}'.",
    "start": "Run /odoo-test:start for {workspace}, analysis {analysis}. Use the existing session and only params.cases when supplied. For each case first save the reliable opening and data entry commands with handoff=true, then extend to a full recipe where possible. Check each case separately. For confirmed cases approve valid scripts yourself; if unconfirmed ask before approval. Leave unsupported cases to AI drive and report why. Do not block the other cases. Then: oqa dashboard done {id}.",
    "repair": "Session {session}, case {case}, command {command}. Follow /odoo-test:run. Read repair/CASE.request.json. For mode drive use the same browser, continue from the current screen without repeating executed actions, record the remaining steps with --record, then oqa dashboard done {id} (continues automatically). Otherwise write a locator patch only, then oqa dashboard done {id} and let the user press Continue.",
}


def add_parser(sub):
    parser = sub.add_parser("dashboard", help="the web shell for the plugin on port 8787")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser tab")
    parser.add_argument("--session", help="open this session")
    parser.add_argument("--browser", help="the old live view of an exploration browser (oqa browser open)")
    parser.set_defaults(run=run_open)
    group = parser.add_subparsers(dest="action", required=False)
    group.add_parser("serve", help="run the server in the foreground").set_defaults(run=run_serve)
    group.add_parser("status", help="running, agent listening, requests waiting").set_defaults(run=run_status)
    nxt = group.add_parser("next", help="the agent takes the next request, waiting for one")
    nxt.add_argument("--wait", type=int, default=0, help="seconds to wait for a request (default: do not wait)")
    nxt.set_defaults(run=run_next)
    for name, handler in (("note", run_note), ("done", run_done), ("fail", run_fail)):
        step = group.add_parser(name, help=f"report on a request: {name}")
        step.add_argument("request")
        step.add_argument("--message", default="" if name != "note" else None, required=name == "note")
        if name == "note":
            step.add_argument("--kind", choices=inbox.NOTE_KINDS, default="step", help="step: what you are doing. thought: what you noticed or decided")
        if name == "done":
            step.add_argument("--result", help="JSON the dashboard keeps with the request")
        step.set_defaults(run=handler)


def run_open(args):
    if args.browser:
        from ..browser import client
        from ..dashboard.live import LivePage
        from ..dashboard.server import serve
        folder = client.directory(args.browser)
        if not folder.is_dir():
            raise OqaError(f"Nothing to show: {folder} does not exist.")
        serve(lambda token: LivePage(token, folder), open_browser=not args.no_browser,
              announce=lambda url: print(f"Live view: {url}  (Ctrl+C to close)", file=sys.stderr, flush=True))
        return
    page = "#/"
    if args.session:
        folder, meta, _ = session.load(args.session)
        page = f"#/w/{meta['workspace']}/s/{args.session}/run"
    address = app.ensure_running(None if args.no_browser else page)
    emit(args, {"url": address + page}, [f"Dashboard: {address}{page}"])


def run_serve(args):
    app.serve(open_path=None if args.no_browser else "#/")


def run_status(args):
    requests = inbox.all_requests(50)
    data = {"running": app.ping(), "url": app.url(), "agent": inbox.agent_connected(),
            "pending": sum(r["status"] == "pending" for r in requests), "running_requests": sum(r["status"] == "running" for r in requests)}
    emit(args, data, [f"dashboard: {'running at ' + app.url() if data['running'] else 'not running'}", f"agent listening: {data['agent']}",
                      f"requests: {data['pending']} pending, {data['running_requests']} running"])


def run_next(args):
    end = time.time() + args.wait
    request = inbox.take_next()
    while request is None and time.time() < end:
        time.sleep(1)
        request = inbox.take_next()
    if request is None:
        print(json.dumps({"request": None}))
        return
    params = {**request["params"], "id": request["id"]}
    print(json.dumps({"request": request, "skill": request["skill"], "instruction": INSTRUCTIONS[request["type"]].format_map(_Missing(params))},
                     ensure_ascii=False, indent=2))


class _Missing(dict):
    def __missing__(self, key):
        return f"<{key}>"


def run_note(args):
    inbox.note(args.request, args.message, args.kind)
    emit(args, {"request": args.request}, [f"Noted on {args.request}."])


def run_done(args):
    result = json.loads(args.result) if args.result else None
    request = inbox.load(args.request)
    if not request:
        raise OqaError(f"No dashboard request {args.request}")
    params = request["params"]
    if request["type"] == "bd":
        from ..testcase import bd_store
        files = bd_store.status(params["workspace"])
        pending = [row["path"] for row in files if row["state"] != "parsed"]
        if not files or pending:
            raise OqaError("Basic Design is not complete. Check oqa bd status before finishing: " + ", ".join(pending or ["no Excel workbooks"]))
    driving = request["type"] == "repair" and params.get("mode") == "drive"
    if driving:
        folder = session.find(params["session"])
        state = home.read_json(folder / "run-state" / (params["case"] + ".json")) or {}
        if request["status"] != "running" or not state.get("driven") or state.get("status") not in ("PASS", "FAIL", "BLOCKED"):
            raise OqaError("Record the AI-controlled case with --record before finishing its active request.")
    inbox.finish(args.request, True, args.message, result)
    if driving and not (folder / "stop").exists():
        app.continue_after_drive(params)
    emit(args, {"request": args.request}, [f"{args.request} done."])


def run_fail(args):
    inbox.finish(args.request, False, args.message)
    emit(args, {"request": args.request}, [f"{args.request} marked failed."])
