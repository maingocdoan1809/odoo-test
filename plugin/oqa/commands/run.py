"""oqa run SESSION: run the cases. A case with a script runs it (hybrid), a case without one pauses for the AI to drive it. Exit 0 all PASS, 10 a FAIL, 11 BLOCKED or stopped, 12 all that ran passed but some ready cases are not tested or wait for the user's decision, 20 paused for a repair."""
import os
import time
from pathlib import Path

from .. import home, session, workspace
from ..browser import client
from ..errors import BLOCKED, FAILED, INCOMPLETE, PAUSED, OqaError
from ..dashboard import helper
from .output import emit
from ..run import drive, history, live, looks, session_run
from ..run.data import lock
from ..run.engine import BLOCKED as CASE_BLOCKED, FAIL, PAUSED as CASE_PAUSED, PASS, STOPPED


def add_parser(sub):
    parser = sub.add_parser("run", help="run the selected cases, handing unfinished steps to the AI")
    parser.add_argument("session")
    parser.add_argument("--case", help="run only this case")
    parser.add_argument("--parallel", type=int, metavar="N", default=int(os.environ.get("ODOO_TEST_PARALLEL") or 3),
                        help="how many browsers may run cases at the same time (default: 3). Only cases with a full script that name their records with {run} run beside others")
    parser.add_argument("--headless", action="store_true", help="no browser window (default: a window opens so you can watch)")
    parser.add_argument("--resume", action="store_true", help="continue the paused cases whose repair is written to repair/CASE.patch.json. A run that is going on takes them by itself")
    parser.add_argument("--wait-ai", action="store_true", help="stay open for the AI's repairs while an agent listens to the dashboard. Run it in the background: an agent that waits for it cannot answer it")
    parser.add_argument("--accept", metavar="CASE", help="the user's decision: count the PASS of a case that needed a changed script")
    parser.add_argument("--reject", metavar="CASE", help="the user's decision: that case stays FAIL")
    parser.add_argument("--rerun", action="store_true", help="forget the result of --case (or of every case that did not PASS) and run it again")
    parser.add_argument("--record", metavar="FILE", help="hand in what the AI saw while driving --case itself (a case without a script)")
    parser.add_argument("--looks", action="store_true", help="list the pictures that wait for the AI to judge them, after the run")
    parser.add_argument("--judge", metavar="FILE", help="store the AI's answers to those pictures")
    parser.add_argument("--stop", action="store_true", help="stop a running session after the current command")
    parser.add_argument("--no-live", action="store_true", help="do not open the live command view")
    parser.set_defaults(run=run)


def exit_code(results, left_out=()):
    statuses = {r["status"] for r in results.values() if r}
    if CASE_PAUSED in statuses:
        return PAUSED
    if FAIL in statuses:
        return FAILED
    if statuses & {CASE_BLOCKED, STOPPED}:
        return BLOCKED
    return INCOMPLETE if left_out or history.NEEDS_USER in statuses else 0


def count(results):
    return {k: sum(1 for r in results if r and r["status"] == k) for k in (PASS, history.NEEDS_USER, FAIL, CASE_BLOCKED, CASE_PAUSED, STOPPED)}


def record(args, folder, analysis):
    case = next((c for c in analysis["cases"] if c["id"] == args.case), None)
    if not case:
        raise OqaError("--record needs --case CASE, a case of this session")
    data = home.read_json(Path(args.record))
    result = drive.record(folder, case, data)
    emit(args, result, [f"{case['id']}: {result['status']}" + (f" ({result['reason']})" if result["reason"] else ""),
                        f"Dashboard agent: finish the request with oqa dashboard done ID. Manual run: continue with oqa run {args.session}."])
    return 0


def verdict(args, folder, analysis):
    case_id = args.accept or args.reject
    if session.is_running(folder):
        raise OqaError("Decide after the run ends.")
    try:
        status = session_run.decide(folder, analysis, case_id, bool(args.accept))
    except ValueError as error:
        raise OqaError(str(error)) from error
    emit(args, {"session": args.session, "case": case_id, "status": status}, [f"{case_id}: {status}"])
    return 0


def run_again(args, folder, analysis):
    """The run that goes on takes the case: nothing is started here."""
    try:
        live.ask(folder, args.case, session_run.approved(folder, analysis, args.case)[0][0][1])
    except ValueError as error:
        raise OqaError(str(error)) from error
    emit(args, {"session": args.session, "queued": args.case}, [f"{args.case} is queued: the run that goes on runs it again now."])
    return 0


def turn(folder, db):
    """What a run does while another session uses the database: say so once, and stay marked as running so it is not started twice."""
    told = []

    def waiting(other):
        session.mark_running(folder, other)
        if other not in told:
            told.append(other)
            print(f"Waiting for {other}: it uses the database {db} now. Only one session at a time can test on it.", flush=True)
    return waiting


def run(args):
    folder, meta, analysis = session.load(args.session)
    if args.stop:
        (folder / "stop").write_text("stop", encoding="utf-8")
        emit(args, {"stop": True}, [f"Stop requested for {args.session}: the case ends after its current command."])
        return 0
    if args.looks:
        rows = looks.pending(folder)
        emit(args, rows, [f"{r['case']} step {r['step']}: {r['expected']}\n" + "\n".join(f"    {x['ask']}\n    {x['picture']}" for x in r["looks"]) for r in rows] or ["No picture waits."])
        return 0
    if args.judge:
        done = looks.judge(folder, analysis, home.read_json(Path(args.judge)))
        left = len(looks.pending(folder))
        emit(args, {"done": done, "left": left}, [f"{case}: {status}" for case, status in done.items()] + [f"{left} step(s) still wait."])
        return 0
    if args.record:
        return record(args, folder, analysis)
    if args.accept or args.reject:
        return verdict(args, folder, analysis)
    if session.is_running(folder) and args.rerun and args.case and not args.resume:
        return run_again(args, folder, analysis)
    if session.is_running(folder):
        raise OqaError(f"{args.session} is running now. It takes repairs by itself, so do not start it again. To stop it: oqa run {args.session} --stop")
    (folder / "stop").unlink(missing_ok=True)
    if args.rerun:
        again = session_run.reset(folder, args.case)
        print(f"Run again: {', '.join(again) or 'nothing to run again'}", flush=True)
    if not args.no_live:
        from ..dashboard import app

        page = "#/w/" + meta["workspace"] + "/s/" + args.session + "/run"
        print(f"Live commands: {app.ensure_running(page)}{page}", flush=True)
    target = workspace.env(workspace.load(meta["workspace"]), meta["env"])
    with lock.hold(target["url"], target["db"], args.session, turn(folder, target["db"]), (folder / "stop").exists) as mine:
        if not mine:
            session.unmark_running(folder)
            emit(args, {"session": args.session, "stopped": True}, ["Stopped before it began: another session was using the database."])
            return BLOCKED
        started = time.time()
        results, left_out = session_run.run(args.session, folder, meta, analysis, args.case, headed=not args.headless,
                                  parallel=max(1, args.parallel), report=lambda line: print(line, flush=True),
                                  ai=helper.Helper(args.session, meta["workspace"], args.headless, bool(args.case), args.parallel, args.wait_ai))
    code = exit_code(results, left_out)
    summary = count(results.values())
    everything = session_run.whole_session(folder, analysis, results, left_out)          # --case runs one case, the report still has them all
    home.write_json(folder / "result.json", {"session": args.session, "workspace": meta["workspace"], "seconds": round(time.time() - started, 1),
                                             "summary": count(everything), "not_run": sorted(left_out), "cases": everything})
    if code != PAUSED:
        try:
            from ..run import report as xlsx
            xlsx.write(folder)
        except Exception as error:      # a report problem never changes the result of the run
            print(f"report not written: {error}")
    held = {r["paused"].get("browser") for r in results.values() if r and r.get("paused")}          # a paused case needs its screen
    for name in client.running_in(folder):
        if name not in held and (code != PAUSED or name != session.browser_name(args.session)):
            try:
                client.call(name, "close")
            except OqaError:
                pass
    lines = [f"{k}: {v}" for k, v in summary.items() if v]
    if left_out:
        lines.append(f"NOT TESTED ({len(left_out)}): {', '.join(sorted(left_out))}. Their recipes are not approved yet: the session is incomplete.")
    if code == PAUSED:
        paused = looks.first_pause([r["paused"] for r in results.values() if r["status"] == CASE_PAUSED])
        request = f"Request: {session.request_file(folder, paused['case'])}"
        if paused.get("mode") == "look":
            lines.append(f"{len(looks.pending(folder))} step(s) wait for the AI to judge a picture: oqa run {args.session} --looks, then --judge FILE")
        elif paused.get("mode") == "drive":
            lines += [f"Paused at {paused['case']}: {paused['error']}", request,
                      f"Inspect with oqa browser snapshot --name {paused.get('browser') or session.browser_name(args.session)}, then: oqa run {args.session} --case {paused['case']} --record FILE"]
        else:
            lines += [f"Paused at {paused['case']} {paused['command']}: {paused['error']}", request,
                      f"Write {{\"args\": {{...}}}} to {folder / 'repair' / (paused['case'] + '.patch.json')}, then: oqa run {args.session} --resume"]
    emit(args, {"session": args.session, "summary": summary, "exit": code}, lines)
    return code
