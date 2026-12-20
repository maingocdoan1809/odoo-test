"""`oqa session ...`, `oqa knowledge ...`: the steps of the CLI that coordinates a run (it reads the workbook, writes the scripts, starts `oqa batch`)."""
import json
import sys
import time
from pathlib import Path

from . import OqaError, analyze, intake, store, workbook, workspace
from .run import batch, calibrate, judge
from .session_cli import _ids, _load_json, _print, cmd_knowledge, register as _register_cli  # noqa: F401


def _new(a):
    from .odoo import sitemap
    if not sitemap.load(a.ws, a.profile):
        raise OqaError(f"No Odoo map for {a.ws}/{a.profile}: run `oqa sitemap build --ws {a.ws} --profile {a.profile}` first.")
    sid = store.new_session(a.ws, str(Path(a.file).resolve()), {"profile": a.profile, "mode": "coordinator", "judge": True,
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


def _run(a):
    """Runs the confirmed session in this process (blocks until it is DONE or STOPPED). The dashboard does the same on Confirm."""
    batch.run_session(a.session, ids=_ids(a), scripts=a.scripts, env_name=a.env, headless=not a.headed, parallel=a.parallel, enforce_gates=True)
    _print(batch.summary(a.session))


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
    """Which selected cases already have a script (stored on the case or in --scripts) and which still need one."""
    sess = store.session(a.session)
    if not sess:
        raise OqaError(f"No session {a.session}")
    have, need = [], []
    for c in store.cases(a.session):
        if c["selected"] and c["verdict"] != "PASS":
            (have if batch._script_for(a.session, c, a.scripts) else need).append(c["id"])
    _print({"phase": sess["phase"], "with_script": have, "need_script": need})


WATCHED = {"confirmed": "the user confirmed on the dashboard: write the scripts and run `oqa batch` (or the dashboard runs those that exist)",
           "ready_for_review": "analysis stored: the user can review",
           "evidence_gaps": "some approved steps have no screenshot: see the cases listed below", "case_done": "case finished", "stopped": "the run was stopped",
           "runner_recovered": "the new runner requeued unfinished cases after the previous runner exited",
           "reviewed": "the user changed or answered this case on the dashboard (read it with `session cases`)",
           "error": "the session stopped with an error",
           "judge_needed": "a case ended: its raw result becomes a verdict only through two judges (`session pack` then `session judge`)",
           "case_judged": "the judges decided a case (a SCRIPT outcome goes to `session repair`)",
           "judge_again": "the judges disagree: both answer another round",
           "fail_needs_triage": "a case FAILED: judge it now with `session triage` (product, script, env or bd); it is not a result until then",
           "dashboard_action": "the user clicked on the dashboard (route, case, text below): react to it; a rerun means the scripts must exist, then `oqa batch`"}


def _describe(e):
    data = e.get("data") or {}
    detail = data.get("verdict") or data.get("question") or data.get("text") or data.get("error") or data.get("reason") or ""
    if e["kind"] == "dashboard_action":
        detail = " ".join(str(data[k]) for k in ("route", "case", "cases", "text", "delete") if data.get(k) not in (None, ""))
    if e["kind"] == "runner_recovered":
        detail = ", ".join(data["cases"])
    line = f"{e['kind']}" + (f" {e['case_id']}" if e.get("case_id") else "") + f": {WATCHED[e['kind']]}"
    if detail:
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


def _env_check(a):
    """Compare testcase UI language with the live profile (optionally switching it), and check for profile-hidden fields."""
    from .run import envcheck, gates
    sess = store.session(a.session)
    ws = workspace.load(sess["ws"])
    rpc = batch.rpc_for(ws, sess["data"].get("env") or "main", sess["data"].get("profile") or "admin")
    lang_info = gates.check_and_sync_lang(
        a.session, rpc, sync=getattr(a, "sync_lang", False),
        target_lang=getattr(a, "lang", None), accept=getattr(a, "accept_lang", False),
    )
    found = envcheck.check(a.session, rpc)
    if lang_info.get("mismatch") and not lang_info.get("accepted"):
        then = (f"Language mismatch: testcase expects {lang_info['target_lang']!r} but profile is in {lang_info['live_lang']!r}. "
                f"Run `oqa session env-check --session {a.session} --sync-lang` (or `--accept-lang`), then `oqa session sitemap --session {a.session}`.")
    elif found:
        then = f"tell the user which Settings or apps to enable, or accept BLOCKED for these cases; then run `oqa session sitemap --session {a.session}`"
    else:
        then = f"no hidden-field or language blocker; next read the full sitemap: `oqa session sitemap --session {a.session}`"
    _print({"session": a.session, "lang": lang_info, "likely_blocked": found, "then": then})


def _sitemap(a):
    """Read the full sitemap of every screen in analysis in bounded chunks; records progress for the batch gate."""
    from .run import gates
    sess = store.session(a.session)
    ws = workspace.load(sess["ws"])
    rpc = batch.rpc_for(ws, sess["data"].get("env") or "main", sess["data"].get("profile") or "admin")
    res = gates.read_sitemap(a.session, rpc, screen=a.screen, part=a.part, max_chars=a.max_chars)
    print(res["text"])


def _reference(a):
    """The script API (o.menu, o.step, o.expect_*...), whole or the lines that match --find a|b."""
    from .run import prompts
    text = prompts.api()
    if a.find:
        terms = [part.strip().casefold() for part in a.find.split("|") if part.strip()]
        text = "\n".join(line for line in text.splitlines() if any(term in line.casefold() for term in terms))
    print(text or "No matching API entries.")


def _approve_pass(a):
    """A person looked at a flagged PASS (see `session summary`, `pending_reviews`) and accepts it."""
    done = batch.settle_review(a.session, a.case, "APPROVE", a.reason or "")
    if done:
        batch.finish_if_ready(a.session)
    _print({"case": a.case, "review": "APPROVE", "still_pending": sorted(batch.pending_reviews(a.session))})


def _env_gate(a):
    """Everything the selected cases need from the environment (profiles, PgAdmin, clock), before anything runs.
    --waive lifts one requirement and records the user's own words; the coordinator never waives on its own."""
    from .run import readiness
    ids = _ids(a)
    if a.waive:
        readiness.waive(a.session, a.waive, a.user_said or "", cases=sorted(ids) if ids else None)
    _print(readiness.report(a.session, ids))


def _triage(a):
    """Without --case: the FAILs nobody judged yet. With --case: record the judgement (product, script, env, bd)."""
    if not a.case:
        pending = batch.pending_triage(a.session)
        _print({"pending": pending, "then": "for each: read the evidence and the script, compare with the approved text, then "
                f"`oqa session triage --session {a.session} --case ID --class product|script|env|bd --note ... [--bd-ref ...]`" if pending else "nothing to judge"})
        return
    done = batch.settle_triage(a.session, a.case, a.cls, a.note or "", a.bd_ref or "")
    if done:
        batch.finish_if_ready(a.session)
    _print({"case": a.case, "class": a.cls, "still_pending": sorted(batch.pending_triage(a.session))})


def _pack(a):
    """What one judge reads: the picture to open, the claims, the numbered elements. The verifier's pack hides the raw verdict and the script."""
    if not a.case or not a.role:
        raise OqaError("session pack needs --case and --role author|verifier.")
    print(judge.render(a.session, a.case, a.role))


def _judge(a):
    """Without --case: what waits for the judges. With --case --role --agent --answers: record one judge's answers; the verdict is decided
    by the table in oqa/run/verdict.py when both judges of the round have answered."""
    if not a.case:
        waiting = judge.pending(a.session)
        _print({"pending": waiting, "then": "for each case: `oqa session pack --session %s --case ID --role author` (then --role verifier, "
                "another agent), write the answer file, `oqa session judge --session %s --case ID --role R --agent NAME --answers FILE`"
                % (a.session, a.session) if waiting else "nothing waits for the judges"})
        return
    if not (a.role and a.agent and a.answers):
        raise OqaError("session judge needs --role, --agent and --answers FILE.")
    res = judge.submit(a.session, a.case, a.role, a.agent, _load_json(a.answers))
    if res.get("outcome") and res["outcome"] != "AGAIN":
        batch.finish_if_ready(a.session)
    _print(res)


def _calibrate(a):
    """Measure the judges: build controls (a PASS case with one claim made false) that wait among the real cases. Without --count: the
    measurement so far. A judge that approves a false claim has its PASS approvals reopened for other agents."""
    made = calibrate.create(a.session, a.count) if a.count else []
    _print({"created": made, "measured": calibrate.report(a.session),
            "then": "judge the controls like any case (`session judge`, `session pack`): the tool does not tell which case is a control"
            if made else "run with --count N to build controls"})


def _reject_pass(a):
    batch.settle_review(a.session, a.case, "REJECT", a.reason)
    _print({"case": a.case, "status": "QUEUED", "next": f"fix the script, then `oqa batch --session {a.session} --cases {a.case}`"})


def _digest(a):
    runs = batch.digest(a.session)
    _print("\n".join(runs) if runs else "(no failed or repaired case)")


def _repair(a):
    """Without --run: what each BLOCKED/ERROR case needs (edit the script). With --run: rerun the edited ones (max 2 repairs each)."""
    from .run import repair
    if a.giveup:
        done, closed = repair.give_up(a.session, ids=_ids(a), scripts=a.scripts)
        _print({"given_up": done, "session_closed": closed})
    elif a.run:
        go, waiting = repair.run(a.session, a.scripts, env_name=a.env, headless=not a.headed, parallel=a.parallel)
        _print({"rerun": go, "waiting_for_edit": waiting, "summary": batch.summary(a.session)})
    else:
        _print({"max_repairs": repair.MAX_REPAIRS, "cases": repair.queue(a.session, a.scripts)})


def _summary(a):
    _print(batch.summary(a.session))


def _requeue(a):
    """Queue cases for another run with their old result and screenshots cleared. Without --ids: every unfinished
    or non-PASS case. With --ids: only those; other waiting cases are parked as SKIPPED for this round."""
    from .run.context import case_dir
    wanted = _ids(a)
    queued, parked, kept = [], [], []
    for c in store.cases(a.session):
        if not c["selected"] or (c["analysis"] or {}).get("verdict") == "skip":
            continue
        if (wanted is None and c["verdict"] != "PASS") or (wanted is not None and c["id"] in wanted):
            if judge.enabled(a.session) and (c["result"] or {}).get("judge", {}).get("state") == "done" and c["verdict"] != "PASS" \
                    and (c["result"] or {}).get("judge", {}).get("outcome") != "SCRIPT" and not a.user_said:
                kept.append(c["id"])                       # a judged result is not rerun until it turns green: only the user's word reopens it
                continue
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
            **({"kept_judged": kept, "why": "a judged FAIL, BLOCKED or UNDETERMINED is a result: rerun it only with --user-said \"<the user's words>\""} if kept else {}),
            "next": f"oqa session run --session {a.session}  (parked cases come back with `session requeue` and no --ids)"})


def cmd_session(a):
    {"new": _new, "cases": _cases, "patch-cases": _patch_cases, "drop-cases": _drop_cases, "dump": _dump, "read-layout": _read_layout, "import-cases": _import_cases,
     "prompt": lambda a: print(analyze.build_prompt(analyze._ctx(a.session), analyze.pending(a.session, _ids(a)))[0]),
     "import-analysis": lambda a: _print(analyze.import_answer(a.session, _load_json(a.json), ids=list(_ids(a) or []))),
     "reference": _reference, "run": _run, "watch": _watch, "wait": _wait, "ready": _ready, "digest": _digest, "summary": _summary,
     "env-gate": _env_gate, "triage": _triage, "pack": _pack, "judge": _judge, "calibrate": _calibrate, "approve-pass": _approve_pass, "reject-pass": _reject_pass, "requeue": _requeue, "repair": _repair, "env-check": _env_check, "sitemap": _sitemap}[a.se_cmd](a)
    return 0


def register(sub):
    return _register_cli(sub, cmd_session)
