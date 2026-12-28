"""oqa dashboard: the web shell for the plugin (fixed port 8787), and the commands the agent uses to answer its buttons.

    oqa dashboard                 start it in the background if needed and open it
    oqa dashboard serve           run it in the foreground
    oqa dashboard next [--wait S] the agent takes the next request (analyse, start, repair)
    oqa dashboard watch           one line per event, for a background monitor
    oqa dashboard note|done|fail  the agent reports on a request
    oqa dashboard status          is it running, is an agent listening, what waits
    oqa dashboard --browser NAME  the old live view of an exploration browser
"""
import contextlib
import json
import sys
import time

from .. import home, session
from ..dashboard import activity, app, inbox, watch
from ..errors import OqaError
from ..run import drive, looks, repair, session_run
from .output import emit

INSTRUCTIONS = {
    "chat": "The user wrote to you in the chat of the page, while looking at: {about}. Message: {text}\nTreat it as if they had typed it in this session: answer the question or do the work, and ask before anything you would normally ask about. Show what you do with oqa dashboard note {id} --kind thought --message TEXT. The answer goes to the page, short and in the user's language: oqa dashboard done {id} --message ANSWER.",
    "bd": "Run /odoo-test:bd for workspace {workspace}. Check oqa bd status --ws {workspace}, process new, changed and pending sheets. Check every Ref. Report pages, exclusions and open questions with oqa dashboard done {id}.",
    "analyze": "Run /odoo-test:analyze on {file} for workspace {workspace} (the file is already on disk). Sub-agents the user allows for writing scripts: {agents} (0 or missing: none). After the first case and every 5 cases publish all completed cases: oqa analyze progress DRAFT --ws {workspace} --total N. After final submit: oqa dashboard done {id} --result '{{\"analysis\": \"<analysis id>\"}}'.",
    "answer": "The user sent feedback on analysis {analysis} (workspace {workspace}): {answers} answer(s) and {skipped} skipped case(s). Read it all: oqa analyze answers {analysis} --ws {workspace}. Analyse again in one pass. A skipped case gets verdict skip with skip_reason \"Người dùng bỏ qua\". A case whose questions are all answered can become ready: put what the answers say into its steps, precondition and data (quotes still come from the workbook cells). Questions left unanswered stay needs_info. Then oqa analyze submit with the same id, and: oqa dashboard done {id} --result '{{\"analysis\": \"{analysis}\"}}'.",
    "start": "Run /odoo-test:start for {workspace}, analysis {analysis}. Use the existing session and only params.cases when supplied. For each case first save the reliable opening and data entry commands with handoff=true, then extend to a full recipe where possible. Check each case separately. For confirmed cases approve valid scripts yourself; if unconfirmed ask before approval. Leave unsupported cases to AI drive and report why. Do not block the other cases. Then: oqa dashboard done {id}.",
    "review": "Session {session}: {cases} case(s) did not pass, in scripts that may never have run before. For each FAIL and BLOCKED (oqa session show {session}) open the pictures and decide: the screen is wrong (keep the result) or the script is wrong. A wrong script: correct recipes/CASE.json of the session without changing what the testcase expects, then oqa recipe approve {session} --case CASE and oqa run {session} --case CASE --rerun --headless --no-live. Then: oqa dashboard done {id} --message \"<n> real failures, <n> scripts corrected\".",
    "review_case": "Session {session}: case {case} did not pass, while the other cases go on. Its script may never have run before. Open its pictures (oqa session show {session}) and decide: the screen is wrong (keep the result) or the script is wrong. A wrong script: correct how it finds or operates things in recipes/{case}.json, keep every expected result, entered value and test data, oqa recipe approve {session} --case {case}, then oqa run {session} --case {case} --rerun: the run that goes on runs it again at once, do not stop or start a run. When that is refused, say so in the message. Then: oqa dashboard done {id} --message \"{case}: <real failure | script wrong: why>\".",
    "look": "Session {session}: {steps} step(s) of {cases} case(s) wait for your eyes. The scripts already ran. List them: oqa run {session} --looks. Open every picture, compare it with the expected result, write the answers to a JSON file and store them: oqa run {session} --judge FILE. Judge only what the picture shows, BLOCKED when it does not show it. Then: oqa dashboard done {id}.",
    "repair": "Session {session}, case {case}, command {command}. Follow /odoo-test:run. Read repair/CASE.request.json. For mode drive use the same browser, continue from the current screen without repeating executed actions, record the remaining steps with --record, then oqa dashboard done {id} (continues automatically). The browser named in the request shows the screen as the script left it (no name: only the picture is left). Otherwise write repair/CASE.patch.json: new locating arguments, {{\"retry\": true}} after you did on that screen what the script was missing, or {{\"restart\": true}} after you prepared data the script was missing. The other cases are running meanwhile: do not start oqa run. Then oqa dashboard done {id}: the case goes on by itself from that command. If you cannot get past it: oqa dashboard fail {id} --message REASON marks the case BLOCKED and the run goes on with the next one.",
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
    nxt.add_argument("--take-over", action="store_true", help="listen instead of the agent that does now")
    nxt.set_defaults(run=run_next)
    follow = group.add_parser("watch", help="print a line when a request arrives, a session changes or something is stuck")
    follow.add_argument("--every", type=int, default=60, help="seconds between two full comparisons of the state (default 60)")
    follow.add_argument("--take-over", action="store_true", help="listen instead of the agent that does now")
    follow.set_defaults(run=run_watch)
    group.add_parser("hook", help="Claude Code reports a tool call here (JSON on stdin)").set_defaults(run=run_hook)
    for name, handler in (("note", run_note), ("done", run_done), ("fail", run_fail)):
        step = group.add_parser(name, help=f"report on a request: {name}")
        step.add_argument("request", nargs="?" if name == "note" else None, help="the id of the request" + (" (none: work no request asked for)" if name == "note" else ""))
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
    address = address if address.endswith(page) else address + page
    emit(args, {"url": address}, [f"Dashboard: {address}"])


def run_serve(args):
    app.serve(open_path=None if args.no_browser else "#/")


def only_listener(args):
    """Two agents on one dashboard take each other's requests, so the second one is refused."""
    if args.take_over:
        inbox.beat()
        for request in inbox.all_requests(50):
            if request["status"] == "running":
                inbox.save({**request, "agent": inbox.me()})
    elif inbox.other_agent():
        raise OqaError("Another agent is already listening to the dashboard. Ask the user which one should. To take over: add --take-over")


def run_watch(args):
    only_listener(args)
    watch.follow(app.overview, max(args.every, 1), say=lambda line: print(line, flush=True))


def run_status(args):
    requests = inbox.all_requests(50)
    active = [r for r in requests if r["status"] in watch.ACTIVE]
    data = app.overview() or {"workspaces": []}
    sessions = [s for w in data["workspaces"] for s in w["sessions"] if s["phase"] in ("running", "paused")]
    data = {"running": app.ping(), "url": app.url(), "agent": inbox.agent_connected(),
            "pending": sum(r["status"] == "pending" for r in requests), "running_requests": sum(r["status"] == "running" for r in requests),
            "active": [{"id": r["id"], "type": r["type"], "status": r["status"], "params": r["params"]} for r in active],
            "sessions": [{"id": s["id"], "phase": s["phase"], "counts": s["counts"]} for s in sessions]}
    emit(args, data, [f"dashboard: {'running at ' + app.url() if data['running'] else 'not running'}", f"agent listening: {data['agent']}",
                      f"requests: {data['pending']} pending, {data['running_requests']} running",
                      *(f"  {r['status']}  {watch.describe(r)}  {int(time.time() - r['updated'])}s ago: {r['messages'][-1]['text'] if r['messages'] else 'not taken yet'}" for r in active),
                      *(f"  session {s['id']}  {s['phase']}  {s['counts']}" for s in sessions)])


def run_next(args):
    only_listener(args)
    end = time.time() + args.wait
    request = inbox.take_next()
    while request is None and time.time() < end:
        time.sleep(1)
        request = inbox.take_next()
    if request is None:
        print(json.dumps({"request": None}))
        return
    params = {**request["params"], "id": request["id"]}
    print(json.dumps({"request": request, "skill": request["skill"], "instruction": INSTRUCTIONS["review_case" if request["type"] == "review" and params.get("case") else request["type"]].format_map(_Missing(params))},
                     ensure_ascii=False, indent=2))


class _Missing(dict):
    def __missing__(self, key):
        return f"<{key}>"


def run_hook(args):
    """It runs beside every tool call of every session, so whatever is wrong stays silent."""
    with contextlib.suppress(Exception):
        activity.record(json.load(sys.stdin))


def run_note(args):
    inbox.note(args.request, args.message, args.kind)
    emit(args, {"request": args.request}, [f"Noted on {args.request}." if args.request else "Noted."])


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
    repairing = request["type"] == "repair"
    if repairing and params.get("mode") == "drive":
        folder = session.find(params["session"])
        state = home.read_json(session.state_file(folder, params["case"])) or {}
        if request["status"] != "running" or not state.get("driven") or state.get("status") not in ("PASS", "FAIL", "BLOCKED"):
            raise OqaError("Record the AI-controlled case with --record before finishing its active request.")
    elif repairing:
        folder = session.find(params["session"])
        if request["status"] != "running" or not session.patch_file(folder, params["case"]).is_file():
            raise OqaError(f"Write {session.patch_file(folder, params['case'])} first, or give up with: oqa dashboard fail {args.request} --message REASON")
        check_patch(folder, params["case"])
    inbox.finish(args.request, True, args.message, result)
    if request["type"] == "look":
        folder = session.find(params["session"])
        left = looks.pending(folder)
        if left:
            raise OqaError(f"{len(left)} step(s) still wait for an answer: oqa run {params['session']} --looks")
    if request["type"] == "review":
        session.review(session.find(params["session"]), params.get("case"))
    going = request["type"] in ("repair", "look") and not (folder / "stop").exists()
    if going:
        app.continue_run(params)
    emit(args, {"request": args.request}, [f"{args.request} done." + (" The run continues." if going else "")])


def check_patch(folder, case_id):
    """Say what is wrong with a repair now, while the agent is here, instead of pausing the run again."""
    state = home.read_json(session.state_file(folder, case_id)) or {}
    paused = state.get("paused")
    if not paused:
        raise OqaError(f"{case_id} is not paused any more. Finish with: oqa dashboard fail REQUEST --message REASON")
    patch = home.read_json(session.patch_file(folder, case_id))
    try:
        if repair.restarts(state, patch):
            folder, _, analysis = session.load(folder.name)
            session_run.approved(folder, analysis, case_id)                  # a corrected script counts once it is approved
        else:
            repair.retries(patch) or repair.validate(paused, patch)
    except ValueError as error:
        raise OqaError(f"The repair of {case_id} is refused: {error}") from error


def run_fail(args):
    """A case the agent gives up on is BLOCKED and the run goes on. A run the user stopped stays stopped, its case still paused."""
    request = inbox.load(args.request)
    if not request:
        raise OqaError(f"No dashboard request {args.request}")
    params, going = request["params"], False
    if request["type"] == "repair" and request["status"] in watch.ACTIVE:
        folder, _, analysis = session.load(params["session"])
        case = next((c for c in analysis["cases"] if c["id"] == params.get("case")), None)
        going = bool(case) and not (folder / "stop").exists() and drive.give_up(folder, case, args.message)
    if request["type"] == "look" and request["status"] in watch.ACTIVE:
        folder, _, analysis = session.load(params["session"])
        going = not (folder / "stop").exists()
        if going:
            looks.give_up(folder, analysis, args.message)
    inbox.finish(args.request, False, args.message)
    if going:
        app.continue_run(params)
    emit(args, {"request": args.request}, [f"{args.request} marked failed." + (f" {params.get('case', 'What was not judged')} is BLOCKED, the run continues." if going else "")])
