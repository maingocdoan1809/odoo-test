import json
import queue
import threading
import time
from functools import partial
from contextlib import suppress
from itertools import count
from pathlib import Path

from . import OqaError, analyze, paths, store, workspace
from .agents import host
from .odoo import sitemap
from .odoo.rpc import Odoo as Rpc
from . import replay
from .run import dispatch, lint, preflight, probe, prompts, repair, runlog, taxonomy
from .run.case import can_resume, prune_stale_evidence
from .run.retry_quality import RetryHistory
from .run.script_units import wrote_on_screen
from .run.commands import command_counts
from .run.context import CONTEXT_CHARS, _case_header_lines, build_context, case_dir, failure_text, session_dir  # noqa: F401
from .run.deadline import Deadline, DeadlineExceeded
from .run.runlog import digest_runs  # noqa: F401
from .run.inspection import text_for_agent
from .runner import LiveProc, _children, _children_lock, _run_subprocess, _stop, plan_of
from .ui.intent import Intent

class _Budget(Exception):
    pass


def _limits(sess):
    try:
        ws = workspace.load(sess["ws"])
    except Exception:
        ws = {}
    calls = ws["max_agent_calls"] if ws.get("max_agent_calls") is not None else 16     # 2026-12-08: median 4 calls a case, 6 cases used 14-19
    return (int(ws["max_live_runs"]) if ws.get("max_live_runs") is not None else None), (int(calls) or None)    # 0 = no limit


def _rpc(ws_data, env_name, profile, *, deadline=None):
    e = workspace.env(ws_data, env_name)
    login, pw = workspace.credentials(ws_data, env_name, profile)
    return Rpc(e["url"], e["db"], **({"deadline": deadline} if deadline is not None else {})).login(login, pw)


def run_case(sid, cid, *, ask, runner=_run_subprocess, rpc=None, deadline=None):
    sess = store.session(sid)
    c = store.case(sid, cid)
    plan = plan_of(c)
    expectations = repair.verdict_evidence.approved_expectations((c["analysis"] or {}).get("steps", []))
    rpc_rules = {"setup_allowed": {tuple(s) for s in plan["setup_allowed"]},
                 "under_test": {tuple(t) for t in plan["under_test"]},
                 "expected_fields": plan.get("expected_fields") or {},
                 "case_text": json.dumps([c.get("raw"), c.get("analysis")], ensure_ascii=False)}
    run_number = (c["attempts"] or 0) + 1
    d = case_dir(sid, cid)
    if run_number > 1:
        d = d / f"retry{run_number}"
    d.mkdir(parents=True, exist_ok=True)
    started = time.time()
    store.update_case(sid, cid, status="RUNNING", started=started, attempts=run_number, replay=None)
    store.event(sid, "case_started", cid)
    context = build_context(sid, c, rpc, **({"sitemap_budget": 3500} if deadline is not None else {}))
    previous = c.get("result") or {}
    old_script = Path(c["script"]).read_text(encoding="utf-8-sig") if c.get("script") and Path(c["script"]).is_file() else ""
    write_prompt = prompts.write(context, previous, old_script)
    kept = getattr(ask, "kept", False)              # a Mailbox (sub-agent): first message in full, then only what is new
    if kept:
        from .run import briefs
        if not (briefs.common_dir(sid) / "api.md").is_file():
            briefs.write_common(sid)
        briefs.write_brief(sid, cid, rpc, context)                     # the files stay for the owner to read
        session_text = prompts._read("session.md").replace("{probe_menu}", repair.PROBE_MENU).replace("{rules}", "Follow the shared rules below.")
        case_text = "\n".join(_case_header_lines(sess, c)[0])
        write_prompt = ask.first_turn(briefs.timed_bundle(sid, case_text, context) if deadline else briefs.bundle(context, session_text))
    fixes, rewrites, attempt, per_failure = 0, 0, 0, {}
    blocked = ""
    last_hint = 0
    script_path = d / "script.py"
    res = None
    live_mode = runner is _run_subprocess
    live_numbers = count(1)
    resume = None
    max_live, max_calls = _limits(sess)
    fresh, calls, total = 0, 0, 0                # fresh: browsers whose run did not pass; total: all of them
    fixture_case = {**c, "fixture_run": paths.run_id()}
    profile = (c["analysis"] or {}).get("profile") or sess["data"].get("profile") or "admin"

    def screen_of(xmlid):
        return sitemap.screen(rpc, sess["ws"], profile, xmlid)

    def new_live():
        nonlocal fixture_case, warm_browser
        if warm_browser is not None:
            browser, warm_browser = warm_browser, None
            return browser
        # Setup records are reused only while no run has written on the screen: once one has (an order for the reused
        # customer, an invoice), the next browser gets fresh setup records so lookups stay unique.
        if res and wrote_on_screen(res):
            fixture_case = {**c, "fixture_run": paths.run_id()}
            (d / "fixtures.json").unlink(missing_ok=True)
        return LiveProc(sess, fixture_case, d / f"live{next(live_numbers)}", paths.run_id(),
                        **({"deadline": deadline} if deadline is not None else {}))

    live = warm_browser = None
    recent_failures = []
    retry_history = RetryHistory()
    ask_case = partial(store.ask_agent, sid, ask, case_id=cid, log_dir=d / "agent")
    told_hint = 0
    env_asked = set()

    def ask_review(role, prompt, *, image=None):
        nonlocal fixes, last_hint, calls, told_hint
        if deadline is not None:
            deadline.check()
        if max_calls is not None and calls >= max_calls:
            raise _Budget(f"agent budget used: {calls} agent calls for this case")
        calls += 1
        hints = store.case_hints(sid, cid)[-5:]
        if kept:                                           # the conversation already holds the hints it was told
            hints = [hint for hint in hints if hint["rowid"] > told_hint]
            told_hint = max([told_hint, *(hint["rowid"] for hint in hints)])
        if hints:
            if last_hint != hints[-1]["rowid"]:
                store.event(sid, "hint_read_by_agent", cid, {"hint": hints[-1]["rowid"], "role": role})
            last_hint = hints[-1]["rowid"]
            prompt += ("\n## Operator hints for this testcase\nUse these to navigate or repair the script. "
                       "The approved expectations and setup permissions still apply.\n" +
                       "\n".join(f"- {hint['data']['text']}" for hint in hints))
        if role == "fix":
            fixes += 1
            store.event(sid, "repair_attempt", cid, {"step": step, "attempt": attempt, "hint": last_hint or None})
        return ask_case(role, prompt, **({"image": image} if image else {}))

    ask_review.stateful = kept

    step = 0
    last_exec_code, last_exec_res = None, None
    try:
        if deadline is not None and live_mode:
            with suppress(OSError):
                warm_browser = new_live()
        draft = ask_review("write", write_prompt)
        from .run.code_mode import MAX_EXEC_TURNS, parse_exec
        exec_used = False
        for turn in range(MAX_EXEC_TURNS if kept else 0):     # map lookups or live EXEC exploration before the first full script
            snippet = parse_exec(draft) if live_mode else None
            if snippet:
                live = live or new_live()
                ran = live.exec_code(snippet)
                exec_used = True
                store.event(sid, "code_exec", cid, {"step": 0, "ok": ran.get("ok"), "error": ran.get("error")})
                last_exec = turn + 1 >= MAX_EXEC_TURNS
                tail = ("\nNow answer with the complete `def test(o, data):` script in one ```python block."
                        if last_exec else
                        "\nBatch any remaining checks into ONE `EXEC` snippet, or answer now with the full `def test(o, data):` script.")
                draft = ask_review("write", f"Live EXEC {turn + 1}/{MAX_EXEC_TURNS} result:\n"
                                   + json.dumps(ran, ensure_ascii=False, default=str)[:8000] + tail)
                continue
            command = repair._probe_command(draft) if rpc is not None else None
            if not command:
                break
            looked = probe.map_lookup(command, rpc, sess["ws"], profile)
            store.event(sid, "map_lookup", cid, {"actions": [item.get("action") for item in looked]})
            draft = ask_review("write", "Lookup results:\n" + json.dumps(looked, ensure_ascii=False, default=str)[:12000]
                               + "\nNow answer with the full script in one ```python block.")
        if exec_used and live is not None:
            live.close()
            live = None
        try:
            code = host.extract_code(draft)
        except host.HostError:
            code = draft
        store.event(sid, "script_written", cid)
        while not _stop.is_set():
            if deadline is not None:
                deadline.check()
            attempt += 1
            problems = lint.check(code, session_id=sid, case_id=cid, **rpc_rules)
            blocker, dependency = "", None
            if not problems and rpc is not None:
                blocker, dependency, problems = preflight.check(code, screen_of, rpc, intent=Intent(plan))
            observation = ""
            if blocker and blocker in env_asked:          # the agent kept a field this profile cannot see
                res = {"verdict": "BLOCKED", "error": f"preflight: {blocker}", "dependency": dependency, "steps": [],
                       "error_class": "ENV"}
                store.event(sid, "preflight", cid, {"blocked": blocker})
                break
            if (not blocker and not problems and (live is None or not live_mode) and max_live is not None
                    and (fresh >= max_live or total >= 2 * max_live)):
                blocked = f"Run budget used: {total} fresh browser runs ({fresh} without a pass); workspace max_live_runs={max_live}"
                break
            if blocker:                                   # ask first: the testcase may not need that field at all
                env_asked.add(blocker)
                res = {"verdict": "BLOCKED", "error": f"preflight: {blocker}", "steps": [], "error_class": "ENV",
                       "env_dependency": dependency}
                failure = (f"Preflight found a field this profile cannot see:\n{blocker}\nIf an approved step or expectation "
                           "needs it on screen, answer `VERDICT BLOCKED [BLOCKER]: <why>`. Otherwise send the script without it, "
                           "for example when Odoo's defaults already meet the precondition. A control used only for optional setup "
                           "does not block the testcase if existing fixtures or another UI path satisfy the same precondition.")
                step = -1
                store.event(sid, "preflight", cid, {"asked": blocker})
            elif not problems:
                paths.write_text(script_path, code)
                try:
                    if live_mode:
                        if live is not None and resume is not None and last_exec_code is not None and not can_resume(last_exec_code, code, resume, last_exec_res):
                            resume = None
                            live.close(trace=True)
                            live = None
                        opened_browser = live is None
                        if opened_browser:
                            live, fresh, total = new_live(), fresh + 1, total + 1
                        res = live.run(script_path, resume)
                        if opened_browser and res.get("verdict") == "PASS":
                            fresh -= 1
                    else:
                        total += 1
                        res = runner(sess, c, script_path, d / f"run{attempt}", paths.run_id())
                        fresh += res.get("verdict") != "PASS"
                except (OSError, OqaError) as error:
                    res = {"verdict": "ERROR", "error": f"Could not run the UI script: {error}", "steps": []}
                store.event(sid, "run", cid, {"attempt": attempt, "verdict": res.get("verdict", "ERROR"), "error": res.get("error", "")[:300],
                                             "seconds": res.get("seconds"), "from_step": resume, "commands": command_counts(res)})
                if not live_mode and res["verdict"] in ("PASS", "BLOCKED"):
                    break
                if live_mode:
                    res["inspection"] = live.inspect() if live else {}
                    observation = text_for_agent(res["inspection"], res.get("error"))
                failure = failure_text(res, diagnosis=not observation)      # the live snapshot replaces the old one
                step = next((s["n"] for s in res.get("steps", []) if s["status"] in ("ERROR", "FAIL")), 0)
                last_exec_code, last_exec_res = code, res
                if live_mode and step > 0:
                    resume = step
                else:
                    resume = None
            else:
                checked = "preflight" if any("preflight:" in p for p in problems) else "script rules"
                res = {"verdict": "ERROR", "error": f"{checked}: " + "; ".join(problems), "steps": [], "error_class": "SCRIPT"}
                failure = ("The script does not match the screens this profile gets, or breaks these rules (fix them):\n"
                           + "\n".join(f"- {p}" for p in problems))
                step = -1
                store.event(sid, "lint", cid, {"problems": problems})
            failure_key = repair.failure_key(step, res)
            tries = per_failure.get(failure_key, 0)
            failed_command = retry_history.record(code, res)
            repeated_pass = retry_history.repeated_pass(res)
            if repeated_pass:
                failure += ("\nThe rerun produced the same UI evidence. Judge the approved checks already observed "
                            "or identify the specific missing evidence. Do not request an unchanged rerun.")
            if tries == 2:
                failure += ("\nTwo repairs reached the same failure. Replan the path from the approved goal, "
                            "use live evidence to locate an alternative, and revise preparation if it caused the failure.")
                store.event(sid, "alternate_strategy_requested", cid, {"step": step, "reason": "Same failure after two repairs"})
                store.event(sid, "advisor_needed", cid, {"step": step, "error": str(res.get("error") or "")[:240]})
            error_class = res.get("error_class") or taxonomy.classify(res)
            res["error_class"] = error_class
            fix_prompt = prompts.repair(stateful=kept, context=context, code=code, failure=failure,
                                        guidance=taxonomy.GUIDANCE.get(error_class, ""),
                                        observation=observation if (res.get("inspection") or {}).get("page") else "",
                                        recent=recent_failures)

            def review_event(kind, data):
                store.event(sid, kind, cid, {"attempt": attempt, **data})

            fixed, blocked = repair.review(res, code, step, fix_prompt, ask_review, review_event,
                                            approved=plan["steps"], can_repair=not repeated_pass, expectations=expectations, repeated=tries > 0,
                                            expected_fields=plan.get("expected_fields"),
                                            non_default_before=plan.get("non_default_before"),
                                            audit_context=context if expectations else None,
                                            retry_history=retry_history, failed_command=failed_command,
                                            probe=getattr(live, "probe", None) if (res.get("inspection") or {}).get("page")
                                            else None,
                                            exec_code=getattr(live, "exec_code", None) if (res.get("inspection") or {}).get("page")
                                            else None)
            if fixed is None:
                break
            recent_failures.append(f"Attempt {attempt}, step {step}: {res['verdict']} {res.get('error', '')[:300]}")
            rewrites += 1
            per_failure[failure_key] = tries + 1
            if step != -1:
                if resume is not None and not can_resume(last_exec_code or code, fixed, resume, last_exec_res or res):
                    resume = None
                    live.close(trace=True)
                    live = None
                elif live is not None and resume is None:
                    live.close()
                    live = None
            code = fixed
            store.event(sid, "script_fixed", cid, {"fix": rewrites, "step": step, "resumed_from": resume})
    except (_Budget, DeadlineExceeded) as e:
        res = res or {"verdict": "ERROR", "error": "", "steps": []}
        blocked = f"Budget reached ({e})"
        store.event(sid, "budget", cid, {"reason": str(e)})
    except host.HostError as e:
        res = res or {"verdict": "ERROR", "error": "", "steps": []}
        blocked = "The agent could not complete the review"
        res["error"] = f"{res.get('error', '')} (agent: {e})".strip()
        store.event(sid, "agent_error", cid, {"error": str(e)})
        if "refused" in str(e):
            stop(sid, reason=str(e))
    browser = live or warm_browser
    if browser is not None:
        browser.close(trace=bool(res) and res.get("verdict") != "PASS")
    if _stop.is_set():
        return {"verdict": "STOPPED", "steps": []}
    res = res or {"verdict": "ERROR", "steps": [], "error": "No execution result was produced"}
    if res.get("env_dependency") and res["verdict"] == "BLOCKED":     # the agent confirmed or kept the gap
        res["dependency"] = res.pop("env_dependency")
    if blocked or res["verdict"] not in repair.FINAL:
        detail = res.get("error")
        reason = blocked or "Automation could not reach a verified result"
        res.update(verdict="BLOCKED", error=f"{reason}. {detail}" if detail else reason)
    verdict, finished = res["verdict"], time.time()
    res["fixes"] = fixes
    retry = store.finish_case(sid, cid, res, str(script_path) if script_path.exists() else None, finished, last_hint)
    store.event(sid, "case_done", cid, {"verdict": verdict, "seconds": round(finished - started, 1), "fixes": fixes})
    runlog.append(sid, cid, res, seconds=finished - started, agent_calls=calls,
                  code_execs=sum(1 for e in store.events(sid, 0, cid) if e["kind"] == "code_exec"))
    if retry:
        store.event(sid, "hint_retry", cid)
    if verdict == "PASS":
        runlog.require_review(sid, cid)
        prune_stale_evidence(case_dir(sid, cid), res)
        if deadline is None:
            _replay_queue.put((sid, cid, False))
    return res


_replay_queue = queue.Queue()

def _run_replay(*args, **options):
    return _run_subprocess(*args, **options)

def replay_case(sid, cid):
    return replay.request(sid, cid, _replay_queue, _run_replay)


def runner_active(sid):
    try:
        with host.run_lock(session_dir(sid) / "runner.lock"):
            return False
    except host.RunnerBusy:
        return True


def worker_count(sess, ws, workers=None):
    return workers or sess["data"].get("workers") or int(ws.get("workers", 2))


def run_session(sid, *, runner=_run_subprocess, workers=None):
    sess = analyze.require_confirmed(sid)
    with host.run_lock(session_dir(sid) / "runner.lock"):
        sess = analyze.require_confirmed(sid)
        recovered = []
        for case in store.cases(sid):
            if case["selected"] and case["status"] == "RUNNING":
                store.update_case(sid, case["id"], status="STOPPED")
                recovered.append(case["id"])
        if recovered:
            store.event(sid, "runner_recovered", data={"cases": recovered})
        return _run_owned_session(sid, sess, runner, workers)


def _run_owned_session(sid, sess, runner, workers):
    from .run import briefs, mailbox
    mailbox.reset(sid, [c["id"] for c in store.cases(sid) if c["selected"] and c["status"] in ("QUEUED", "STOPPED")])
    ws = workspace.load(sess["ws"])
    workers = worker_count(sess, ws, workers)
    case_timeout, run_timeout = (sess["data"].get(key) for key in ("case_timeout", "run_timeout"))
    run_deadline = Deadline(run_timeout, "Session", reserve=min(3, run_timeout / 10)) if run_timeout else None
    bounded = bool(case_timeout or run_timeout)
    review_deadlines = {}
    briefs.write_common(sid)
    _stop.clear()
    unfinished = dispatch.unfinished_replays(sid, sess["phase"])
    if not bounded:
        replay.start(_replay_queue, _run_replay)
        for cid in unfinished:
            _replay_queue.put((sid, cid, False))
    rpc_cache = {}
    rpc_lock = threading.Lock()

    def one(cid):
        if _stop.is_set():
            return
        start = time.monotonic()
        deadline = (Deadline(case_timeout, "Case", run_deadline, reserve=min(5, case_timeout / 10), deferred=True)
                    if case_timeout else run_deadline)
        if deadline is not None:
            review_deadlines[cid] = deadline
        c = store.case(sid, cid)
        if c["verdict"] == "PASS" and cid in unfinished and bounded:
            replay.run_bounded(sid, cid, partial(_run_replay, deadline=deadline))
            return
        profile = (c["analysis"] or {}).get("profile") or "admin"
        rpc = None
        try:
            if runner is _run_subprocess:
                if deadline is not None:
                    rpc = _rpc(ws, "main", profile, deadline=deadline)
                else:
                    with rpc_lock:
                        if profile not in rpc_cache:
                            rpc_cache[profile] = _rpc(ws, "main", profile)
                        rpc = rpc_cache[profile]
        except OqaError:
            pass
        box = mailbox.Mailbox(sid, cid, stop=_stop.is_set, deadline=deadline)
        result = {}
        try:
            result = run_case(sid, cid, ask=box, runner=runner, rpc=rpc,
                              **({"deadline": deadline} if deadline is not None else {})) or {}
        finally:
            box.finish(result)
        if deadline is not None:
            replay_result = replay.run_bounded(sid, cid, partial(_run_replay, deadline=deadline)) if result.get("verdict") == "PASS" else {}
            store.event(sid, "case_timing", cid, {"seconds": round(time.monotonic() - start, 3),
                                                 "replay": replay_result.get("status")})

    dispatch.run(sid, workers, one, _stop.is_set, drain=(lambda: None) if bounded else _replay_queue.join,
                 deadline=run_deadline, review_deadlines=review_deadlines if bounded else None,
                 replay_again=unfinished if bounded else ())


def stop(sid, reason="user"):
    _stop.set()
    with _children_lock:
        procs = list(_children)
    for p in procs:
        paths.kill_tree(p)
    for c in store.cases(sid):
        if c["status"] == "RUNNING":
            store.update_case(sid, c["id"], status="STOPPED")
    store.set_phase(sid, "STOPPED")
    store.event(sid, "stopped", data={"reason": reason})
