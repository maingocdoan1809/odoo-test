import json
import queue
import re
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from functools import partial
from itertools import count
from pathlib import Path

from . import OqaError, analyze, paths, store, workspace
from .agents import host
from .odoo import catalog, meta, sitemap
from .odoo.rpc import Odoo as Rpc
from .run import lint, repair
from .run.case import can_resume
from .run.commands import command_counts
from .run.inspection import text_for_agent
from .runner import LiveProc, _children, _run_subprocess, _stop, plan_of

PROMPTS = Path(__file__).parent / "agents" / "prompts"
MAX_FIXES = 6                 # across the case; at most two repairs for the same failure
CONTEXT_CHARS = 32000         # ~8k tokens


def session_dir(sid):
    sess = store.session(sid)
    return paths.ws_dir(sess["ws"]) / "sessions" / sid


def case_dir(sid, cid):
    return session_dir(sid) / "cases" / cid.replace("!", "_").replace("/", "_")


def _rpc(ws_data, env_name, profile):
    e = workspace.env(ws_data, env_name)
    login, pw = workspace.credentials(ws_data, env_name, profile)
    return Rpc(e["url"], e["db"]).login(login, pw)


def build_context(sid, c, rpc=None):
    sess = store.session(sid)
    ws = sess["ws"]
    a = c["analysis"] or {}
    profile = a.get("profile") or sess["data"].get("profile") or "admin"
    lines = [f"# Case {c['id']}: {c['raw'].get('title', '')}", f"Profile: {profile}", ""]
    if c["raw"].get("precondition"):
        lines += ["## Precondition (workbook)", c["raw"]["precondition"], ""]
    if a.get("answers"):
        lines.append("## Approved user clarifications")
        for question in a.get("questions") or []:
            answer = a["answers"].get(question)
            if answer:
                lines.extend([f"- Question: {question}", f"  Answer: {answer}"])
        lines.append("")
    lines.append("## Approved steps")
    decisions = a.get("decisions") or {}
    for s in a.get("steps", []):
        o = s.get("oracle") or {}
        lines.append(f"{s['n']}. {s.get('action', '')}\n   expected: {s.get('expected', '')}\n   basis: {o.get('source', '')} {o.get('ref', '')}: \"{o.get('quote', '')}\"")
        if s.get("database") is not None:
            lines.append(f"   database rows expected (PgAdmin): {json.dumps(s['database'], ensure_ascii=False)}")
    if a.get("conflicts"):
        lines.append("\n## User's choice on BD/testcase conflicts")
        for k, cf in enumerate(a["conflicts"]):
            lines.append(f"- step {cf.get('step')}: follow {decisions.get(str(k), '?')} (testcase: {cf.get('testcase')} | BD: {cf.get('bd')})")
    tested = a.get("under_test", [])
    lines.append("\n## What the testcase checks (do these on the screen)\n" + ("\n".join(f"- {m} {op}" for m, op in tested) or "- (see steps)"))
    for via, title in (("rpc", "Approved setup over RPC (only inside o.setup())"), ("ui", "Approved preparation on screen (perform before the first check)")):
        setup = [s for s in a.get("setup", []) if s.get("via") == via]
        if setup:
            lines += [f"\n## {title}", *[f"- {s.get('model', '')}.{s.get('op', '')}: {s.get('what')} ({s.get('why') or 'approved preparation'})" for s in setup]]
    if a.get("files"):
        lines.append("\n## Case files (data.file)\n" + "\n".join(f"- {f}" for f in a["files"]))
        supplied_dir = sess["data"].get("files_dir")
        supplied = {p.name.casefold() for p in Path(supplied_dir).iterdir() if p.is_file()} if supplied_dir and Path(supplied_dir).is_dir() else set()
        missing = [f for f in a["files"] if Path(f).name.casefold() not in supplied]
        if missing:
            lines.extend(["\n## Missing input files (tool preflight)", *(
                f"- Generate {name!r} from the approved testcase before step 1 with data.file({Path(name).name!r}, text=...) "
                "for CSV/TXT/JSON/XML/DOCX/XLSX. For XLSX you can also pass rows=[...]." for name in missing)])
    models = {m for m, _ in tested} | {s.get("model") for s in a.get("setup", [])}
    navigation = catalog.navigation_notes(sitemap.load(ws, profile) or {}, models, a.get("screens", []))
    if navigation:
        lines.extend(["\n## Relevant Odoo navigation", navigation])
    mention = set()
    for s in a.get("steps", []):
        mention |= set(w.strip("'\".,:;()") for w in (s.get("action", "") + " " + s.get("expected", "")).split())
    if rpc is not None:
        for x in a.get("screens", []):
            try:
                scr = sitemap.screen(rpc, ws, profile, x)
                lines += ["", meta.describe(scr, mention)]
            except Exception as e:
                lines += ["", f"## Screen {x}: cannot read ({e})"]
    know = [k for k in store.knowledge(ws, "approved") if not k["model"] or k["model"] in models or k["screen"] in a.get("screens", [])]
    if know:
        lines.append("\n## Known about this project\n" + "\n".join(f"- {k['text']}" for k in know[:30]))
    notes = [e for e in store.events(sid) if e["kind"] == "lesson"]
    if notes:
        lines.append("\n## Learned earlier in this session\n" + "\n".join(f"- {e['data'].get('text')}" for e in notes[-15:]))
    text = "\n".join(lines)
    text = text[:CONTEXT_CHARS] + "\n(cut: context limit)" if len(text) > CONTEXT_CHARS else text
    paths.write_text(case_dir(sid, c["id"]) / "context.md", text)
    return text


def failure_text(res):
    lines = [f"Verdict: {res['verdict']}", f"Error: {res.get('error')}"]
    for s in res.get("steps", []):
        lines.append(f"- step {s['n']} {s['status']}: {s.get('error', '')} checks={[c['detail'] for c in s.get('checks', [])]}")
    if res.get("diagnosis"):
        lines.append("Tool diagnosis:\n" + json.dumps(res["diagnosis"], ensure_ascii=False, indent=1)[:6000])
    return "\n".join(lines)

def run_case(sid, cid, *, ask=host.ask, runner=_run_subprocess, rpc=None):
    sess = store.session(sid)
    c = store.case(sid, cid)
    plan = plan_of(c)
    expectations = repair.verdict_evidence.approved_expectations((c["analysis"] or {}).get("steps", []))
    rpc_rules = {"setup_allowed": {tuple(s) for s in plan["setup_allowed"]},
                 "under_test": {tuple(t) for t in plan["under_test"]}}
    run_number = (c["attempts"] or 0) + 1
    d = case_dir(sid, cid)
    if run_number > 1:
        d = d / f"retry{run_number}"
    d.mkdir(parents=True, exist_ok=True)
    started = time.time()
    store.update_case(sid, cid, status="RUNNING", started=started, attempts=run_number, replay=None)
    store.event(sid, "case_started", cid)
    context = build_context(sid, c, rpc)
    api = (PROMPTS / "api.md").read_text(encoding="utf-8")
    write_prompt = (PROMPTS / "write.md").read_text(encoding="utf-8").replace("{api}", api).replace("{context}", context)
    previous = c.get("result") or {}
    if previous.get("verdict") == "BLOCKED":
        write_prompt += "\n## Previous blocked attempt\n" + failure_text(previous)
        if c.get("script") and Path(c["script"]).is_file():
            write_prompt += "\nPrevious script to repair:\n\n" + Path(c["script"]).read_text(encoding="utf-8-sig")
    fixes, rewrites, attempt, per_failure = 0, 0, 0, {}
    blocked = ""
    last_hint = 0
    script_path = d / "script.py"
    res = None
    live_mode = runner is _run_subprocess
    live_numbers = count(1)
    resume, last_resumed = None, None

    def new_live():
        return LiveProc(sess, c, d / f"live{next(live_numbers)}", paths.run_id())

    live = None
    recent_failures = []
    ask_case = partial(store.ask_agent, sid, ask, case_id=cid, log_dir=d / "agent")
    def ask_review(role, prompt, *, image=None):
        nonlocal fixes, last_hint
        hints = store.case_hints(sid, cid)[-5:]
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

    step = 0
    try:
        draft = ask_review("write", write_prompt)
        try:
            code = host.extract_code(draft)
        except host.HostError:
            code = draft
        store.event(sid, "script_written", cid)
        while not _stop.is_set():
            attempt += 1
            problems = lint.check(code, **rpc_rules)
            observation = ""
            if not problems:
                paths.write_text(script_path, code)
                try:
                    if live_mode:
                        if live is None:
                            live = new_live()
                        res = live.run(script_path, resume)
                    else:
                        res = runner(sess, c, script_path, d / f"run{attempt}", paths.run_id())
                except (OSError, OqaError) as error:
                    res = {"verdict": "ERROR", "error": f"Could not run the UI script: {error}", "steps": []}
                    store.event(sid, "run", cid, {"attempt": attempt, "verdict": res.get("verdict", "ERROR"), "error": res.get("error", "")[:300],
                                              "seconds": res.get("seconds"), "from_step": resume, "commands": command_counts(res)})
                if not live_mode and res["verdict"] in ("PASS", "BLOCKED"):
                    break
                if live_mode:
                    res["inspection"] = live.inspect() if live else {}
                    observation = text_for_agent(res["inspection"], res.get("error"))
                failure = failure_text(res)
                step = next((s["n"] for s in res.get("steps", []) if s["status"] in ("ERROR", "FAIL")), 0)
                if live_mode and step > 0 and last_resumed != step:
                    resume = step
                else:
                    resume = None
                last_resumed = resume
            else:
                res = {"verdict": "ERROR", "error": "script rules: " + "; ".join(problems), "steps": []}
                failure = "The script breaks these rules (fix them):\n" + "\n".join(f"- {p}" for p in problems)
                step = -1
                store.event(sid, "lint", cid, {"problems": problems})
            failure_key = repair.failure_key(step, res)
            tries = per_failure.get(failure_key, 0)
            can_repair = rewrites < MAX_FIXES and tries < 2
            if not can_repair and res["verdict"] not in repair.FINAL:
                blocked = f"Step {step}: repair budget exhausted after {rewrites} accepted repairs"
                break
            fix_prompt = ((PROMPTS / "fix.md").read_text(encoding="utf-8").replace("{api}", api).replace("{context}", context)
                          .replace("{script}", code).replace("{failure}", failure))
            if (res.get("inspection") or {}).get("page"):
                fix_prompt += "\n## Current Playwright snapshot\n" + observation
            if recent_failures:
                fix_prompt += "\n## Recent failed attempts\n" + "\n".join(recent_failures[-3:])

            def review_event(kind, data):
                store.event(sid, kind, cid, {"attempt": attempt, **data})

            fixed, blocked = repair.review(res, code, step, fix_prompt, ask_review, review_event,
                                            approved=plan["steps"], can_repair=can_repair, expectations=expectations, repeated=tries > 0,
                                            probe=getattr(live, "probe", None) if (res.get("inspection") or {}).get("page") else None)
            if fixed is None:
                break
            recent_failures.append(f"Attempt {attempt}, step {step}: {res['verdict']} {res.get('error', '')[:300]}")
            rewrites += 1
            per_failure[failure_key] = tries + 1
            if resume is not None and not can_resume(code, fixed, resume, res):
                resume = last_resumed = None
                live.close(trace=True)
                live = None
            elif live is not None and resume is None:
                live.close()
                live = None
            code = fixed
            store.event(sid, "script_fixed", cid, {"fix": rewrites, "step": step, "resumed_from": resume})
    except host.HostError as e:
        res = res or {"verdict": "ERROR", "error": "", "steps": []}
        blocked = "The agent could not complete the review"
        res["error"] = f"{res.get('error', '')} (agent: {e})".strip()
        store.event(sid, "agent_error", cid, {"error": str(e)})
        if "refused" in str(e):
            stop(sid, reason=str(e))
    if live is not None:
        live.close(trace=bool(res) and res.get("verdict") != "PASS")
    if _stop.is_set():
        return {"verdict": "STOPPED", "steps": []}
    res = res or {"verdict": "ERROR", "steps": [], "error": "No execution result was produced"}
    if blocked or res["verdict"] not in repair.FINAL:
        detail = res.get("error")
        reason = blocked or "Automation could not reach a verified result"
        res.update(verdict="BLOCKED", error=f"{reason}. {detail}" if detail else reason)
    verdict, finished = res["verdict"], time.time()
    res["fixes"] = fixes
    retry = store.finish_case(sid, cid, res, str(script_path) if script_path.exists() else None, finished, last_hint)
    store.event(sid, "case_done", cid, {"verdict": verdict, "seconds": round(finished - started, 1), "fixes": fixes})
    if retry:
        store.event(sid, "hint_retry", cid)
    if verdict == "PASS":
        _replay_queue.put((sid, cid))
    return res


_replay_queue = queue.Queue()


def _replayer():
    tasks = _replay_queue
    while True:
        sid, cid = tasks.get()
        try:
            sess, c = store.session(sid), store.case(sid, cid)
            script, plan, result = Path(c["script"]), plan_of(c), c["result"] or {}
            observed = [v for v in result.get("observed", []) if re.fullmatch(r"[A-Z]{1,6}[-/]?\d{3,}", str(v))]
            problems = lint.check(script.read_text(encoding="utf-8-sig"), run_keys=result.get("run_keys", []), observed=observed,
                                  setup_allowed=set(map(tuple, plan["setup_allowed"])), under_test=set(map(tuple, plan["under_test"])))
            if problems:
                store.event(sid, "script_rules", cid, {"problems": problems})
                store.update_case(sid, cid, replay={"status": "BLOCKED", "detail": problems})
                continue
            res = _run_subprocess(sess, c, script, case_dir(sid, cid) / "replay", paths.run_id())
            attempt = res["verdict"]
            status = attempt if attempt in repair.FINAL else "BLOCKED"
            store.update_case(sid, cid, replay={"status": status, "error": res.get("error", ""), "seconds": res.get("seconds"),
                                               "interrupted": attempt == "ERROR"})
            store.event(sid, "replay", cid, {"status": status, "attempt_status": attempt, "seconds": res.get("seconds"),
                                            "commands": command_counts(res)})
            if status == "PASS":
                keep_script(sess["ws"], sess, c)
        except Exception as e:  # noqa: BLE001
            store.update_case(sid, cid, replay={"status": "BLOCKED", "error": str(e), "interrupted": True})
            store.event(sid, "replay", cid, {"status": "BLOCKED", "attempt_status": "ERROR", "error": str(e)})
        finally:
            tasks.task_done()


def keep_script(ws, sess, c):
    lib = paths.ws_dir(ws) / "scripts"
    name = Path(sess["workbook"]).stem + "__" + c["id"].replace("!", "_").replace("/", "_") + ".py"
    meta_ = {"case": c["id"], "workbook": sess["workbook"], "session": sess["id"], "plan": plan_of(c), "profile": (c["analysis"] or {}).get("profile", "admin"),
             "title": c["raw"].get("title", "")}
    src = Path(c["script"]).read_text(encoding="utf-8")
    header = "# oqa script\n# " + json.dumps(meta_, ensure_ascii=False) + "\n"
    paths.write_text(lib / name, header + src)


def run_session(sid, *, ask=host.ask, runner=_run_subprocess, workers=None):
    sess = analyze.require_confirmed(sid)
    ws = workspace.load(sess["ws"])
    workers = workers or int(ws.get("workers", 4))
    _stop.clear()
    threading.Thread(target=_replayer, daemon=True).start()
    for c in store.cases(sid) if sess["phase"] == "STOPPED" else []:
        replay = c["replay"] or {}
        if c["selected"] and c["verdict"] == "PASS" and c["script"] and (not replay or replay.get("interrupted")):
            _replay_queue.put((sid, c["id"]))
    rpc_cache = {}

    def one(cid):
        if _stop.is_set():
            return
        c = store.case(sid, cid)
        profile = (c["analysis"] or {}).get("profile") or "admin"
        try:
            if profile not in rpc_cache:
                rpc_cache[profile] = _rpc(ws, "main", profile) if runner is _run_subprocess else None
        except OqaError:
            rpc_cache[profile] = None
        run_case(sid, cid, ask=ask, runner=runner, rpc=rpc_cache[profile])

    store.set_phase(sid, "RUN")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        active = {}
        while not _stop.is_set():
            running = set(active.values())
            queued = [c["id"] for c in store.cases(sid)
                      if c["selected"] and c["status"] in ("QUEUED", "STOPPED") and c["id"] not in running]
            for cid in queued[:workers - len(active)]:
                active[pool.submit(one, cid)] = cid
            if active:
                finished, _ = wait(active, timeout=1, return_when=FIRST_COMPLETED)
                for future in finished:
                    active.pop(future)
                    future.result()
                continue
            _replay_queue.join()
            if _stop.is_set():
                break
            if not store.advance_if_idle(sid, "RUN", "REPORT"):
                continue
            from . import report
            report.write(sid)
            digest(sid, ask=ask)
            if _stop.is_set() or store.advance_if_idle(sid, "REPORT", "DONE"):
                break
            store.set_phase(sid, "RUN")


def stop(sid, reason="user"):
    _stop.set()
    for p in list(_children):
        paths.kill_tree(p)
    for c in store.cases(sid):
        if c["status"] == "RUNNING":
            store.update_case(sid, c["id"], status="STOPPED")
    store.set_phase(sid, "STOPPED")
    store.event(sid, "stopped", data={"reason": reason})


def digest(sid, *, ask=host.ask):
    runs = []
    for c in store.cases(sid):
        r = c["result"] or {}
        if r.get("fixes") or r.get("verdict") in ("FAIL", "BLOCKED"):
            runs.append(f"{c['id']} {r.get('verdict')} fixes={r.get('fixes')} error={str(r.get('error'))[:300]}")
    if not runs:
        return []
    try:
        prompt = (PROMPTS / "digest.md").read_text(encoding="utf-8").replace("{runs}", "\n".join(runs))
        items = host.extract_json(store.ask_agent(sid, ask, "digest", prompt, log_dir=session_dir(sid) / "agent"))
    except Exception:
        return []
    ws = store.session(sid)["ws"]
    for it in items if isinstance(items, list) else []:
        store.add_knowledge(ws, it.get("text", ""), model=it.get("model", ""), screen=it.get("screen", ""), kind=it.get("kind", "quirk"),
                            evidence=f"{sid} {it.get('evidence', '')}", status="draft")
    return items
