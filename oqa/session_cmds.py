"""`oqa session ...`, `oqa knowledge ...`: the steps a coordinating Claude session takes. No agent CLI is started here."""
import json
import sys
import time
from pathlib import Path

from . import OqaError, analyze, flow, intake, store, workbook, workspace
from .run import mailbox
from .session_cli import _ids, _load_json, _print, _text, cmd_knowledge, register as _register_cli  # noqa: F401


def _new(a):
    from .odoo import sitemap
    if not sitemap.load(a.ws, a.profile):
        raise OqaError(f"No Odoo map for {a.ws}/{a.profile}: run `oqa sitemap build --ws {a.ws} --profile {a.profile}` first.")
    limits = {key: getattr(a, key) for key in ("workers", "case_timeout", "run_timeout") if getattr(a, key, None) is not None}
    if any(value <= 0 for value in limits.values()):
        raise OqaError("Worker count and time limits must be positive.")
    sid = store.new_session(a.ws, str(Path(a.file).resolve()), {"profile": a.profile, "mode": "coordinator", **limits,
                            "refs": [str(Path(r).resolve()) for r in a.refs or []], "files_dir": str(Path(a.files).resolve()) if a.files else ""})
    try:
        cases = workbook.read(a.file, a.cases)
    except OqaError:
        cases = []
    if cases and all(c["steps"] or c["expected"] for c in cases):
        store.add_cases(sid, cases)
        store.event(sid, "intake", data={"cases": len(cases), "how": "header"})
        report = intake.audit(sid)
        _print({"session": sid, "cases": len(cases), "read_by": "header", "doubts": report,
                "next": f"Check what was read before analysing: `session cases --session {sid}`; fix titles with `session patch-cases`, "
                        f"add or replace cases with `session import-cases`, remove with `session drop-cases`; then `session prompt`."})
    else:
        _print({"session": sid, "cases": 0, "read_by": "none",
                "next": f"No header table: `oqa session dump --session {sid}` prints the cells and how to describe the layout; then "
                        f"`oqa session read-layout --session {sid} layout.json` copies the text from the cells."})


def _dump(a):
    print(workbook.LAYOUT_PROMPT + "\n\n" + workbook.dump(store.session(a.session)["workbook"]))


def _read_layout(a):
    """The coordinator mapped the layout (see `dump`); the cell text is copied from the workbook, never retyped."""
    layout = _load_json(a.json)
    cases = workbook.read_by_layout(store.session(a.session)["workbook"], layout if isinstance(layout, list) else [layout])
    store.add_cases(a.session, cases)
    store.event(a.session, "intake", data={"cases": len(cases), "how": "layout"})
    _print({"session": a.session, "cases": len(cases), "audit": intake.audit(a.session)})


def _cases(a):
    _print({"audit": intake.audit(a.session), "cases": intake.listing(a.session)})


def _patch_cases(a):
    items = _load_json(a.json)
    _print(intake.patch(a.session, items if isinstance(items, list) else [items]))


def _drop_cases(a):
    _print(intake.drop(a.session, [i for i in a.ids.split(",") if i]))


def _import_cases(a):
    cases = _load_json(a.json)
    cases = cases if isinstance(cases, list) else [cases]
    for c in cases:
        if not isinstance(c, dict) or not c.get("id"):
            raise OqaError("every case needs an `id`")
        c.setdefault("key", c["id"])
        for k in ("sheet", "row", "title", "precondition", "steps", "expected", "role", "data"):
            c.setdefault(k, "")
        c.setdefault("rows", [c["row"]] if c["row"] != "" else [])
    store.add_cases(a.session, cases)
    store.event(a.session, "intake", data={"cases": len(cases), "how": "coordinator"})
    _print({"session": a.session, "cases": len(cases)})


def _briefs(a):
    from .run import briefs
    sess = store.session(a.session)
    common = briefs.write_common(a.session)
    out = {"common": str(common / "common.md"), "briefs": {}}
    wanted = _ids(a)
    for c in store.cases(a.session):
        if c["selected"] and c["analysis"] and (wanted is None or c["id"] in wanted):
            profile = c["analysis"].get("profile") or sess["data"].get("profile") or "admin"
            try:
                rpc = flow._rpc(workspace.load(sess["ws"]), a.env, profile)
            except OqaError:
                rpc = None                      # Odoo not reachable: the brief then has no live screen description
            out["briefs"][c["id"]] = str(briefs.write_brief(a.session, c["id"], rpc))
    _print(out)


def _run(a):
    """Runs the confirmed session in this process (blocks until it is DONE or STOPPED). The dashboard does the same on Confirm."""
    flow.run_session(a.session, workers=a.workers)
    _print({"session": a.session, "phase": store.session(a.session)["phase"]})


def _wait(a):
    """Blocks until the session leaves REVIEW (the user confirmed on the dashboard) or `--timeout` seconds pass."""
    end = time.time() + a.timeout
    while time.time() < end:
        phase = store.session(a.session)["phase"]
        if phase not in ("ANALYZE", "REVIEW"):
            break
        time.sleep(2)
    _print({"session": a.session, "phase": store.session(a.session)["phase"]})


def _ready(a):
    """Show worker capacity and cases with an open mailbox."""
    sess = store.session(a.session)
    if not sess:
        raise OqaError(f"No session {a.session}")
    out = []
    cases = store.cases(a.session)
    for c in cases:
        box = mailbox.folder(a.session, c["id"])
        if c["selected"] and box.is_dir() and not (box / "done.json").is_file():
            out.append({"case": c["id"], "status": c["status"], "question": (box / "question.md").read_text(encoding="utf-8") if (box / "question.md").is_file() else None})
    _print({"phase": sess["phase"], "workers": flow.worker_count(sess, workspace.load(sess["ws"])),
            "cases": len(cases), "waiting": out})


WATCHED = {"confirmed": "the user confirmed on the dashboard: the run starts", "ready_for_review": "analysis stored: the user can review",
           "agent_waiting": "work published; standby workers claim it directly; in single-case mode, start an oqa-case sub-agent for this case",
           "agent_claimed": "a standby worker claimed this case",
           "agent_turn_ready": "a new turn is ready; wake its current worker now if it is idle",
           "agent_stalled": "sub-agent has not picked up its turn yet (knowledge added to it): start or wake the oqa-case agent",
           "agent_question": "a sub-agent asked the USER on the dashboard and waits there for the answer: do not answer it yourself; if the user is not on the dashboard, tell them in one line which case waits and what it asks",
           "review_required": "a PASS carries a review flag and is not final until reviewed: run oqa-reviewer (`session review-packet`), then `session approve-pass` or `session reject-pass`",
           "advisor_needed": "case repeated the same error: consult oqa-advisor (`session advise`) and send advice via `session hint`",
           "runner_recovered": "the new runner requeued unfinished cases after the previous runner exited",
           "user_hint": "the user sent a hint for this case", "reviewed": "the user changed or answered this case on the dashboard (read it with `session cases`)", "case_done": "case finished", "stopped": "the run was stopped",
           "error": "the session stopped with an error",
           "dashboard_action": "the user clicked on the dashboard (route, case, text below): react to it; a rerun/resume/replay means case agents will be needed"}


def _describe(e):
    data = e.get("data") or {}
    detail = data.get("verdict") or data.get("question") or data.get("text") or data.get("error") or data.get("reason") or ""
    if e["kind"] == "dashboard_action":
        detail = " ".join(str(data[k]) for k in ("route", "case", "cases", "text", "delete") if data.get(k) not in (None, ""))
    if e["kind"] == "runner_recovered":
        detail = ", ".join(data["cases"])
    if e["kind"] == "review_required":
        detail = ", ".join(data.get("flags") or [])
    if e["kind"] == "agent_claimed":
        detail = f"worker={data.get('worker')} attempt={data.get('attempt')}"
    if e["kind"] == "agent_turn_ready":
        detail = f"turn={data.get('turn')} role={data.get('role')} attempt={data.get('attempt')}"
    if not detail and e["kind"] == "agent_stalled":
        detail = f"turn={data.get('turn')} waited={data.get('waited_s')}s knowledge_added={data.get('knowledge_added')}"
    line = f"{e['kind']}" + (f" {e['case_id']}" if e.get("case_id") else "") + f": {WATCHED[e['kind']]}"
    if detail and e["kind"] != "agent_waiting":
        line += f" | {detail}"
    return line


def _stream(a):
    """For the Monitor tool: one stdout line per event the coordinator must act on, as it happens. It ends when the session
    is DONE or STOPPED (never with --follow). The last event seen is saved, so a monitor started again continues
    where the previous one stopped: nothing is lost between an expiry and the re-arm."""
    from .run.context import session_dir
    cursor = session_dir(a.session) / "monitor.cursor"
    if a.after >= 0:
        after = a.after
    elif cursor.is_file():
        after = int(cursor.read_text() or 0)
    else:
        after = max([e["rowid"] for e in store.events(a.session)] or [0])
    while True:
        phase = store.session(a.session)["phase"]
        events = store.events(a.session, after)
        for e in events:
            after = e["rowid"]
            if e["kind"] in WATCHED:
                print(f"#{e['rowid']} {_describe(e)}", flush=True)
        if events:
            cursor.parent.mkdir(parents=True, exist_ok=True)
            cursor.write_text(str(after))
        if phase in ("DONE", "STOPPED") and not events and not a.follow:
            print(f"session_end {phase}: run `session digest` and tell the user", flush=True)
            return
        time.sleep(1)


def _watch(a):
    """Blocks until something on the dashboard or in a run needs the coordinator, then prints it and exits (run it in the
    background: its exit wakes the coordinator). Run it again with the printed --after to keep watching."""
    if getattr(a, "stream", False):
        return _stream(a)
    after = max(a.after, 0)                    # default 0: events from before this call are reported too, none can be missed
    end = time.time() + a.timeout
    while True:
        found = [e for e in store.events(a.session, after) if e["kind"] in WATCHED]
        phase = store.session(a.session)["phase"]
        if found or (phase in ("DONE", "STOPPED") and not getattr(a, "follow", False)):
            last = max([e["rowid"] for e in store.events(a.session, after)] or [after])
            lines = [_describe(e) for e in found]
            _print({"phase": phase, "events": lines, "after": last,
                    "then": f"act on the events, then run again: session watch --session {a.session} --after {last}"
                            + (" (the session is over: run `session digest`)" if phase == "DONE" else "")})
            return
        if time.time() >= end:
            _print({"phase": phase, "events": [], "after": after, "then": f"nothing new; run again: session watch --session {a.session} --after {after}"})
            return
        time.sleep(1)


def _next(a):
    part = getattr(a, "part", 1)
    text = mailbox.next_turn(a.session, a.case, wait=a.wait if part == 1 else 5, recover=getattr(a, "recover", False))
    return _continue_turn(a, text, part=part)


def _reference(a):
    from .run import prompts
    text = prompts.api()
    command = f"{mailbox.launcher()} session reference --session {a.session}"
    if a.find:
        terms = [part.strip().casefold() for part in a.find.split("|") if part.strip()]
        text = "\n".join(line for line in text.splitlines() if any(term in line.casefold() for term in terms))
        command += f' --find "{a.find}"'
    print(mailbox.page(text or "No matching API entries.", a.part, command))


def _claim(a):
    end = time.monotonic() + a.wait
    while True:
        session = store.session(a.session)
        if not session:
            raise OqaError(f"No session {a.session}")
        if session["phase"] in ("DONE", "STOPPED"):
            return _print(f"DONE: session {session['phase']}")
        case = store.claim_case(a.session, a.worker) if session["phase"] == "RUN" else None
        if case:
            a.case = case
            _print(f"CLAIMED {case}")
            _print(f"Keep the worker active: append --continue-as {a.worker} to each session next and reply command.")
            a.continue_as = a.worker
            text = mailbox.next_turn(a.session, case, wait=1, recover=getattr(a, "recover", False))
            return _continue_turn(a, text)
        if time.monotonic() >= end:
            return _print("WAIT: No unclaimed work yet. Run the same command again.")
        time.sleep(min(0.2, max(0, end - time.monotonic())))


def _env_check(a):
    """Cases whose text names a field the profile cannot see: read before confirming the plan (no browser, no agent)."""
    from .flow import _rpc
    from .run import envcheck
    sess = store.session(a.session)
    ws = workspace.load(sess["ws"])
    found = envcheck.check(a.session, _rpc(ws, sess["data"].get("env") or "main", sess["data"].get("profile") or "admin"))
    _print({"session": a.session, "likely_blocked": found,
            "then": "tell the user which Settings or apps to enable, or accept BLOCKED for these cases" if found else "no case names a hidden field"})


def _next_command(a):
    command = f"{mailbox.launcher()} session next --session {a.session} --case {a.case}"
    worker = getattr(a, "continue_as", None)
    if worker:
        command += f" --continue-as {worker}"
    if getattr(a, "recover", False):
        command += " --recover"
    return command


def _continue_turn(a, text, *, part=1, answered=None):
    worker = getattr(a, "continue_as", None)
    if text and text.startswith("DONE ") and worker:
        _print(f"CASE DONE {a.case}: {text[5:]}")
        a.worker = worker
        a.recover = False
        return _claim(a)
    message = (mailbox.page(text, part, _next_command(a)) if text is not None else
               f"WAIT: no message for {a.case} yet. Run `{_next_command(a)}` again.")
    print((f"[answered {answered}]\n" if answered else "") + message)


def _reply(a):
    """Send the answer, then wait for the next message and print it: one command per turn instead of two."""
    answered = mailbox.reply(a.session, a.case, _text(a.file))
    if a.wait <= 0:
        return _print({"answered": answered})
    text = mailbox.next_turn(a.session, a.case, wait=a.wait)
    return _continue_turn(a, text, answered=answered)


def _wait_answer(sid, cid, qid, wait):
    """Block until the user answers question `qid` on the dashboard (or `wait` seconds pass) and print what the agent must do next."""
    import time
    end = time.time() + max(0, wait)
    while True:
        found = next((q for q in store.questions(sid, cid) if q["id"] == qid), None)
        if found and found["answer"]:
            _print("ANSWER from the user: " + found["answer"]["text"] + "\nContinue the case with this answer (no need to ask again).")
            return
        if time.time() >= end:
            break
        time.sleep(1)
    _print(f"NO ANSWER YET. The question is on the dashboard waiting for the user. Run `session answer --session {sid} --case {cid}` to keep waiting "
           "(it prints the answer as soon as it comes). Do not guess, do not answer it yourself, do not run other commands meanwhile.")


def _ask(a):
    box = mailbox.folder(a.session, a.case)
    box.mkdir(parents=True, exist_ok=True)
    (box / "question.md").write_text(a.question, encoding="utf-8")
    options = [o.strip() for o in (a.options or "").split("|") if o.strip()][:6]
    qid = store.event(a.session, "agent_question", a.case, {"question": a.question[:3000], "options": options})
    _wait_answer(a.session, a.case, qid, a.wait)


def _answer(a):
    pending = [q for q in store.questions(a.session, a.case) if not q["answer"]]
    last = pending[-1] if pending else None
    if last is None:
        done = store.questions(a.session, a.case)
        if not done:
            raise OqaError(f"{a.case} has no question. Ask with `session ask`.")
        last = done[-1]
    _wait_answer(a.session, a.case, last["id"], a.wait)


def _digest(a):
    runs = flow.digest_runs(a.session)
    _print("\n".join(runs) if runs else "(no failed or repaired case)")


def _summary(a):
    from .run import runlog
    _print(runlog.summary(a.session))


def _advise(a):
    from .run import runlog
    _print(runlog.advise_packet(a.session, a.case))


def _review_packet(a):
    from .run import runlog
    _print(runlog.review_packet(a.session, a.case))


def _hint(a):
    _print(store.submit_case_hint(a.session, a.case, a.text))


def _approve_pass(a):
    """The independent review accepted a flagged PASS: it is final and the run may finish."""
    from .run import runlog
    if not store.case(a.session, a.case):
        raise OqaError(f"No case {a.case} in session {a.session}")
    if a.case not in runlog.pending_reviews(a.session):
        raise OqaError(f"{a.case} has no review waiting (only a PASS with a review flag owes one)")
    runlog.settle_review(a.session, a.case, "APPROVE", a.reason or "")
    _print({"case": a.case, "review": "APPROVE", "still_pending": sorted(runlog.pending_reviews(a.session))})


def _reject_pass(a):
    from .run import runlog
    c = store.case(a.session, a.case)
    if not c:
        raise OqaError(f"No case {a.case} in session {a.session}")
    runlog.settle_review(a.session, a.case, "REJECT", a.reason)
    store.update_case(a.session, a.case, status="QUEUED", verdict=None)
    store.event(a.session, "user_hint", a.case, {"text": f"[Reviewer rejected PASS] {a.reason}", "retry": True})
    _print({"case": a.case, "status": "QUEUED", "reason": a.reason})


def _requeue(a):
    """Queue cases for another run with their old result and screenshots cleared. Without --ids: every unfinished
    or non-PASS case. With --ids: only those; other waiting cases are parked as SKIPPED for this round."""
    from .run.context import case_dir
    wanted = _ids(a)
    queued, parked = [], []
    for c in store.cases(a.session):
        if not c["selected"] or (c["analysis"] or {}).get("verdict") == "skip":
            continue
        if (wanted is None and c["verdict"] != "PASS") or (wanted is not None and c["id"] in wanted):
            store.update_case(a.session, c["id"], status="QUEUED", verdict=None, result=None, replay=None)
            if not a.keep_evidence:
                for png in case_dir(a.session, c["id"]).rglob("evidence/*.png"):
                    png.unlink(missing_ok=True)
            queued.append(c["id"])
        elif c["status"] in ("QUEUED", "STOPPED"):
            store.update_case(a.session, c["id"], status="SKIPPED")
            parked.append(c["id"])
    unknown = sorted((wanted or set()) - set(queued))
    store.event(a.session, "requeued", data={"cases": queued, "parked": parked})
    _print({"queued": queued, "parked": parked, "unknown_ids": unknown,
            "next": f"oqa session run --session {a.session}  (parked cases come back with `session requeue` and no --ids)"})


def cmd_session(a):
    {"new": _new, "cases": _cases, "patch-cases": _patch_cases, "drop-cases": _drop_cases, "dump": _dump, "read-layout": _read_layout, "import-cases": _import_cases,
     "prompt": lambda a: print(analyze.build_prompt(analyze._ctx(a.session), analyze.pending(a.session, _ids(a)))[0]),
     "import-analysis": lambda a: _print(analyze.import_answer(a.session, _load_json(a.json), ids=list(_ids(a) or []))),
     "briefs": _briefs, "run": _run, "watch": _watch, "wait": _wait, "ready": _ready, "next": _next, "claim": _claim, "reference": _reference, "reply": _reply, "ask": _ask, "answer": _answer,
     "digest": _digest, "summary": _summary, "advise": _advise, "review-packet": _review_packet, "hint": _hint,
     "approve-pass": _approve_pass, "reject-pass": _reject_pass, "requeue": _requeue, "env-check": _env_check}[a.se_cmd](a)
    return 0


def register(sub):
    return _register_cli(sub, cmd_session)
