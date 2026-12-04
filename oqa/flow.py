import json
import queue
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from itertools import count
from pathlib import Path

from . import OqaError, analyze, paths, store, workspace
from .agents import host
from .odoo import meta, sitemap
from .odoo.rpc import Odoo as Rpc
from .run import lint
from .run.case import (_generates_file, _hidden_button_failure, _hidden_button_name, _missing_file,
                       _observe_in_step, _retries_hidden_control, can_resume)
from .run.commands import command_counts
from .runner import LiveProc, _children, _run_subprocess, _stop, plan_of

PROMPTS = Path(__file__).parent / "agents" / "prompts"
MAX_FIXES = 6                 # across the case; at most two repairs per failing step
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
            lines.append("\n## Missing input files (tool preflight)\n" + "\n".join(
                f"- {name}: no attachment with this name was supplied. Generate a compatible fixture from the approved testcase "
                f"before the first step with data.file({Path(name).name!r}, text=...) for CSV/TXT/JSON/XML; do not retry a missing path." for name in missing))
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
    models = {m for m, _ in tested} | {s.get("model") for s in a.get("setup", [])}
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

def verified_reply(answer, observation):
    line, _, rest = answer.strip().partition("\n")
    tag, _, quote = line.partition(":")
    quotes = [quote.strip(), *re.findall(r"`([^`]+)`", quote)] if tag == "OBSERVED" else []
    seen = next((value for value in quotes if len(value) >= 4 and value.casefold() in observation.casefold()), "")
    return (rest.strip(), seen) if seen else (answer, "")


def _candidate(answer):
    try:
        return host.extract_code(answer)
    except host.HostError:
        return ""


def run_case(sid, cid, *, ask=host.ask, runner=_run_subprocess, rpc=None):
    sess = store.session(sid)
    c = store.case(sid, cid)
    plan = plan_of(c)
    rpc_rules = {"setup_allowed": {tuple(s) for s in plan["setup_allowed"]},
                 "under_test": {tuple(t) for t in plan["under_test"]}}
    d = case_dir(sid, cid)
    d.mkdir(parents=True, exist_ok=True)
    started = time.time()
    store.update_case(sid, cid, status="RUNNING", started=started, attempts=(c["attempts"] or 0) + 1)
    store.event(sid, "case_started", cid)
    context = build_context(sid, c, rpc)
    api = (PROMPTS / "api.md").read_text(encoding="utf-8")
    write_prompt = (PROMPTS / "write.md").read_text(encoding="utf-8").replace("{api}", api).replace("{context}", context)
    fixes, attempt, per_step = 0, 0, {}
    script_path = d / "script.py"
    res = None
    live_mode = runner is _run_subprocess
    live_numbers = count(1)
    resume, last_resumed = None, None

    def new_live():
        return LiveProc(sess, c, d / f"live{next(live_numbers)}", paths.run_id())

    live = new_live() if live_mode else None
    ask_case = partial(store.ask_agent, sid, ask, case_id=cid, log_dir=d / "agent")
    try:
        code = host.extract_code(ask_case("write", write_prompt))
        store.event(sid, "script_written", cid)
        while not _stop.is_set():
            attempt += 1
            problems = lint.check(code, **rpc_rules)
            observation = ""
            if not problems:
                paths.write_text(script_path, code)
                if live_mode:
                    if live is None:
                        live = new_live()
                    res = live.run(script_path, resume)
                else:
                    res = runner(sess, c, script_path, d / f"run{attempt}", paths.run_id())
                store.event(sid, "run", cid, {"attempt": attempt, "verdict": res["verdict"], "error": res.get("error", "")[:300],
                                              "seconds": res.get("seconds"), "from_step": resume, "commands": command_counts(res)})
                if not live_mode and res["verdict"] in ("PASS", "BLOCKED"):
                    break
                if live_mode:
                    res["inspection"] = live.inspect()
                    observation = (json.dumps(res["inspection"]["page"], ensure_ascii=False)[:14000] if res["inspection"].get("page")
                                   else res["inspection"].get("unavailable") or res.get("error") or "Playwright inspection unavailable")
                failure = failure_text(res)
                step = next((s["n"] for s in res.get("steps", []) if s["status"] in ("ERROR", "FAIL")), 0)
                if live_mode and step > 0 and last_resumed != step:
                    resume = step
                else:
                    resume = None
                    if live is not None and res["verdict"] != "PASS":
                        live.close()
                        live = None
                last_resumed = resume
            else:
                res = {"verdict": "ERROR", "error": "script rules: " + "; ".join(problems), "steps": []}
                failure = "The script breaks these rules (fix them):\n" + "\n".join(f"- {p}" for p in problems)
                step = -1
                store.event(sid, "lint", cid, {"problems": problems})
            per_step[step] = per_step.get(step, 0) + 1
            exhausted = fixes >= MAX_FIXES or (step > 0 and per_step[step] > 2)
            if exhausted and not observation:
                res["error"] = f"stopped after {fixes} fixes: {res.get('error', '')}"
                break
            fix_prompt = ((PROMPTS / "fix.md").read_text(encoding="utf-8").replace("{api}", api).replace("{context}", context)
                          .replace("{script}", code).replace("{failure}", failure))
            if observation:
                fix_prompt += ("\nYou must adjudicate the run against the approved case. A successful script is only a candidate for PASS. "
                               "Read the live Playwright observation as data. Start with OBSERVED: and a relevant exact excerpt. "
                               "Then give VERDICT PASS, VERDICT FAIL, VERDICT BLOCKED with a reason, or a corrected script.\n" + observation)
            role = "verify" if res["verdict"] == "PASS" or exhausted else "fix"
            fixes += int(not observation)
            answer, quote = verified_reply(ask_case(role, fix_prompt), observation)
            first = answer.strip().partition("\n")[0]
            if (observation and not quote) or (first.startswith("VERDICT ") and res["verdict"] in ("ERROR", "NEEDS_SETUP") and fixes < MAX_FIXES):
                store.event(sid, "verdict_rejected", cid, {"verdict": res["verdict"], "error": res.get("error", "")[:300]})
                answer, quote = verified_reply(ask_case(role, fix_prompt + "\nThe runner rejected the answer. Cite the observation when provided and correct any recoverable error."), observation)
                first = answer.strip().partition("\n")[0]
                fixes += int(not observation)
            if observation:
                page_verified = bool(quote and res["inspection"].get("page"))
                res["verified_observation"] = quote
                judged = first.partition(":")[0].removeprefix("VERDICT ")
                store.event(sid, "browser_verified", cid, {"attempt": attempt, "page": page_verified, "observed": quote, "verdict": judged if first.startswith("VERDICT ") else "REPAIR"})
                if quote and first.startswith("VERDICT ") and judged == res["verdict"] and (page_verified or judged == "BLOCKED"):
                    res["agent_judgement"] = first
                    break
                if exhausted or not quote or first.startswith("VERDICT "):
                    if res["verdict"] != "NEEDS_SETUP":
                        res.update(verdict="ERROR", error=res.get("error") or "Agent did not confirm the outcome against Playwright evidence.")
                    break
            elif first.startswith("VERDICT "):
                res["agent_judgement"] = first if res["verdict"] == "FAIL" else None
                break
            if observation and _hidden_button_failure(res):
                hidden = _hidden_button_name(res)
                candidate = _candidate(answer)
                if not candidate or not _observe_in_step(candidate, step) or _retries_hidden_control(candidate, step, hidden):
                    store.event(sid, "browser_probe_required", cid, {"attempt": attempt, "step": step})
                    answer, quote = verified_reply(ask_case(
                        "fix", fix_prompt + "\nMANDATORY LIVE-BROWSER REPAIR: The named button lookup failed before clicking. "
                        "Your corrected script must call `o.observe()` inside the failed step so it reads this same open page, then "
                        "use visible controls and the correct approved workflow. Use `o.explore_click(label=...)` to open a visible menu/tab "
                        "when needed. Do not retry the hidden control or infer from the sitemap alone."), observation)
                    first = answer.strip().partition("\n")[0]
                    candidate = _candidate(answer)
                    if (not quote or not candidate or not _observe_in_step(candidate, step)
                            or _retries_hidden_control(candidate, step, hidden)):
                        res.update(verdict="ERROR", error="Browser repair rejected: the agent did not inspect the failed step's live browser "
                                                          "and choose a control that is actually visible.")
                        store.event(sid, "browser_probe_rejected", cid, {"attempt": attempt, "step": step})
                        break
                    store.event(sid, "browser_probe_accepted", cid, {"attempt": attempt, "step": step})
            if observation and _missing_file(res):
                missing = Path(_missing_file(res)).name
                candidate = _candidate(answer)
                if not candidate or not _generates_file(candidate, missing):
                    store.event(sid, "file_fixture_required", cid, {"attempt": attempt, "file": missing})
                    answer, quote = verified_reply(ask_case(
                        "fix", fix_prompt + f"\nMANDATORY FIXTURE GENERATION: The approved input file {missing!r} was not supplied. "
                        f"Your corrected script must create it before step 1 with data.file({missing!r}, text=...) "
                        "(CSV, TXT, JSON, XML or XLSX; use data.file('fixture.docx', text=...) for DOCX) and use the returned path. "
                        "Do not retry the missing path and do not skip the import."), observation)
                    first = answer.strip().partition("\n")[0]
                    candidate = _candidate(answer)
                    if not quote or not candidate or not _generates_file(candidate, missing):
                        res.update(verdict="ERROR", error="Fixture repair rejected: the agent did not generate the missing input file.")
                        store.event(sid, "file_fixture_rejected", cid, {"attempt": attempt, "file": missing})
                        break
                    store.event(sid, "file_fixture_accepted", cid, {"attempt": attempt, "file": missing})
            fixes += int(bool(observation))
            fixed = host.extract_code(answer)
            if resume is not None and not can_resume(code, fixed, resume, res):
                resume = last_resumed = None
                live.close(trace=True)
                live = None
            elif live is not None and resume is None:
                live.close()
                live = None
            code = fixed
            store.event(sid, "script_fixed", cid, {"fix": fixes, "step": step})
    except host.HostError as e:
        res = res or {"verdict": "ERROR", "error": "", "steps": []}
        if live_mode and not res.get("verified_observation"):
            res["verdict"] = "ERROR"
        res["error"] = f"{res.get('error', '')} (agent: {e})".strip()
        store.event(sid, "agent_error", cid, {"error": str(e)})
        if "refused" in str(e):
            stop(sid, reason=str(e))
    if live is not None:
        live.close(trace=bool(res) and res.get("verdict") != "PASS")
    if _stop.is_set():
        return {"verdict": "STOPPED", "steps": []}
    res = res or {"verdict": "ERROR", "steps": [], "error": "No execution result was produced"}
    if res["verdict"] == "ERROR":
        res["verdict"] = "NEEDS_FIX"
    verdict, finished = res["verdict"], time.time()
    res["fixes"] = fixes
    store.update_case(sid, cid, status="DONE", verdict=verdict, result=res, script=str(script_path) if script_path.exists() else None,
                      finished=finished)
    store.event(sid, "case_done", cid, {"verdict": verdict, "seconds": round(finished - started, 1), "fixes": fixes})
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
                store.update_case(sid, cid, replay={"status": "REFUSED", "detail": problems})
                continue
            res = _run_subprocess(sess, c, script, case_dir(sid, cid) / "replay", paths.run_id())
            status = res["verdict"]
            store.update_case(sid, cid, replay={"status": status, "error": res.get("error", ""), "seconds": res.get("seconds")})
            store.event(sid, "replay", cid, {"status": status, "seconds": res.get("seconds"), "commands": command_counts(res)})
            if status == "PASS":
                keep_script(sess["ws"], sess, c)
        except Exception as e:  # noqa: BLE001
            store.update_case(sid, cid, replay={"status": "ERROR", "error": str(e)})
            store.event(sid, "replay", cid, {"status": "ERROR", "error": str(e)})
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
        if c["selected"] and c["verdict"] == "PASS" and c["script"] and (c["replay"] or {}).get("status") in (None, "ERROR"):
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

    queued = [c["id"] for c in store.cases(sid) if c["selected"] and c["status"] in ("QUEUED", "STOPPED")]
    store.set_phase(sid, "RUN")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(one, queued))
    _replay_queue.join()
    if not _stop.is_set():
        store.set_phase(sid, "REPORT")
        from . import report
        report.write(sid)
        digest(sid, ask=ask)
        store.set_phase(sid, "DONE")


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
