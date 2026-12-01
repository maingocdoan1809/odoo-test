"""The whole process as one script. 'oqa next' reads the session, decides the next thing to do and answers in directives (see directives.py); the coordinator only
carries them out. Everything the old SKILL.md asked the coordinator to remember is decided here: when to plan, whom to give a case to, when to reuse an agent, what to check
when one is done, what to do when one dies.

    phase ANALYZE   self       analyse roughly (the coordinator), then the user reviews
          CONNECT   run        oqa connect
          CONFIRM   run/ask    build the strategy, the user approves it
          EXECUTE   the planner (Sonnet) runs AHEAD of the executors (Haiku): it prepares the resources of the cases not yet at their turn. Every case with a plan
                    goes to an executor at once: to an idle one that has done related work (message_agent) or to a new one while a slot is free
          REPORT    run oqa report, one digest agent for the knowledge summary, the user saves it

Invariant (tests/test_next_flow.py): every case without a result has an owner (the planner preparing it, the executor working it) or a stated reason to wait (a
prerequisite, a free slot, the planner's next window, the user). view()['orphans'] must be empty."""
import json
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

from . import agents, autostart, case_context, claims, directives, events, hostcmd, knowledge_flow, live, operation_plans, planned_run, prompts, scheduler, settle
from .state import GateError
from .store import read_json, write_json

STALE_S = 180            # an agent that was sent work and ran no oqa command in this time never started it
CONTRACT = ("Carry out every directive exactly as written, in this reply. Then run oqa next again (with --done AGENT --directive ID --report-file FILE when an agent reports). "
            "You decide nothing else: no model, no agent, no case, no wording. Never do an agent's work yourself.")
TERMINAL = ("pass", "fail", "blocked")


# --- small things -------------------------------------------------------------------
def oqa(session):
    return hostcmd.oqa()


def command(session, *words):
    return f"{oqa(session)} {' '.join(words)} --ws {session.ws} --session {session.id}"


preamble = hostcmd.preamble


def dashboard_link(session):
    url = autostart.dashboard_running()
    return f"{url}#{quote(session.ws)}/{quote(session.id)}" if url else "(the dashboard is not running: start it with oqa dashboard)"


def _fs_file(session):
    return session.dir / "flow.json"


def _fs(session):
    data = read_json(_fs_file(session), {}) or {}
    for key in ("repairs", "reopens", "noverdict", "avoid", "idle_handled", "settled_turns", "settle_wait", "asked"):
        data.setdefault(key, {} if key != "asked" else [])
    data.setdefault("cursor", 0)
    data.setdefault("reported", False)
    return data


def _save(session, fs):
    write_json(_fs_file(session), fs)


def _map(session, items):
    return {case: scheduler.profile_of(case, item, None, claims._difficulty(item)) for case, item in items.items()}


def _notes_text(session):
    recent = claims.notes(session, 8)
    return ("Shared notes (latest):\n" + "\n".join(f"  [{n['agent']}{' ' + n['case'] if n['case'] else ''}] {n['text']}" for n in recent)) if recent else ""


# --- directives -----------------------------------------------------------------------
def _issue(session, kind, role, agent, case, prompt_name, step, why, description, summary="", **vars_):
    """One directive that starts (spawn_agent) or messages (message_agent) an agent, with its finished prompt."""
    did = directives.next_id(session)
    marker = f"[oqa:{did}/{agent}]"
    scratch = Path(tempfile.gettempdir()) / "oqa" / session.id / agent
    scratch.mkdir(parents=True, exist_ok=True)
    text = prompts.render(prompt_name, marker=marker, agent=agent, session=session.id, workspace=session.ws, oqa_preamble=preamble(session), case=case or "", scratch=scratch, **vars_)
    text = prompts.expand(text, hostcmd.oqa(), session.ws, session.id, agent)
    if kind == "spawn_agent":
        entry = directives.agent_entry(role, agent, case, text, agents.host_params(role), description)
    else:
        entry = directives.message_entry(role, agent, case, text, summary or description)
    made = directives.make(session, kind, step, why, agents=[entry])
    assert made["directive_id"] == did
    events.append(session.dir, "agent_issued", agent=agent, role=role, directive=did)
    return made


def busy_count(session, held=None):
    """Executors at work: the agents holding a case, and the agents that are still finishing one (a case has its result before its agent has reported: until then the
    agent is not free and its slot is not either, or its next case would go to a new agent instead of to it)."""
    held = claims.table(session) if held is None else held
    names = {entry["agent"] for entry in held.values() if entry["fresh"]}
    names |= {name for name, rec in agents.load(session).items() if not name.startswith("_") and rec["role"] == "executor" and rec["alive"] and rec.get("cur")}
    return len(names)


def _plain(session, action, step, why, **fields):
    return directives.make(session, action, step, why, **fields)


def _wait(session, why, until=True):
    words = ("wait", "--until", "dispatch", "--timeout", "30") if until else ("wait",)
    return _plain(session, "wait", "4", why, then={"wait": command(session, *words), "when_it_returns": "oqa next"})


def _ask(session, step, why, say, wait_words=("wait",)):
    return _plain(session, "ask_user", step, why, say=say + f"\nDashboard: {dashboard_link(session)}", then={"wait": command(session, *wait_words), "when_it_returns": "oqa next"})


def _run(session, step, why, *words):
    return _plain(session, "run", step, why, run=command(session, *words), then={"after": "oqa next"})


def _self(session, step, why, prompt_name, **vars_):
    return _plain(session, "self", step, why, prompt=prompts.render(prompt_name, oqa=oqa(session), **vars_))


# --- the process, phase by phase ----------------------------------------------------------
def step(session, done=None, report_file=None, directive=None):
    """The answer of oqa next: {"v", "session", "phase", "directives": [...], "pipeline", "waiting_on", "orphans", "capacity"}. Idempotent: when nothing changed it
    answers with a wait directive, never with a duplicate of an earlier one."""
    fs = _fs(session)
    out, settled = [], []
    if done:
        out += _done(session, fs, done, report_file, directive=directive, settled=settled)
    out += _drain_idle(session, fs, settled)
    state = session.state()
    if state["phase"] in ("EXECUTE", "REPORT") and not (state.get("stopped") or state["waiting"]):
        out += _settle_quiet_executors(session, fs, state["results"], settled)
        state = session.state()
    phase = state["phase"]
    if state.get("stopped"):
        out.append(_ask(session, "-", "The user stopped the test.", "The user stopped the test. Do nothing until they resume it.", ("wait",)))
    elif state["waiting"] and phase != "DONE":
        out.append(_ask(session, "-", "The session is waiting for the user.", f"The user owes an answer: {state['waiting']['question']}", ("wait",)))
    elif phase == "ANALYZE":
        out += _analyze(session)
    elif phase == "CONNECT":
        out.append(_run(session, "2", "Sign every profile in (PgAdmin too when the workspace declares it). If PgAdmin cannot connect, stop and tell the user to run oqa init.", "connect"))
    elif phase == "CONFIRM":
        out += _confirm(session, state)
    elif phase == "EXECUTE":
        out += _execute(session, fs)
        state = session.state()
        if state["phase"] == "REPORT" and not out:
            out += _report(session, fs)
    elif phase == "REPORT" and not out:
        out += _report(session, fs)
    elif phase == "DONE":
        out.append(_plain(session, "done", "7", "The session is finished.", say=f"The session is finished. Results: {session.dir}"))
    _save(session, fs)
    if not out:
        out.append(_wait(session, "Every agent is working or waiting for something; nothing to hand out now."))
    return {"v": 1, "session": session.id, "workspace": session.ws, "phase": session.state()["phase"], "contract": CONTRACT, "settled": settled, "directives": out, **view(session)}


def _analyze(session):
    situation = ("The analysis was handed in before and the user has reviewed it: read oqa analyze --template again (it carries their answers, feedback and files), fix those cases and submit again IN THIS SAME SESSION. Do not run oqa session new."
                 if (session.dir / "analysis.json").is_file() else "This is the first analysis of this workbook.")
    return [_self(session, "1", "Analyse the cases roughly; the user reviews them next.", "self_analyze", situation=situation)]


def _confirm(session, state):
    strategy = session.dir / "strategy.json"
    if not state.get("strategy_sha") or not strategy.is_file():
        return [_run(session, "3", "Build the strategy the user must approve.", "strategy")]
    return [_ask(session, "3", "Only the user confirms the strategy.",
                 f"Show the user the strategy ({session.dir / 'strategy.md'}) and ask them to approve it on the dashboard. You may not confirm for them.", ("wait",))]


def _settle_quiet_executors(session, fs, results, settled):
    """Settle a recorded verdict if the executor's completion notification never arrives."""
    out = []
    now = time.time()
    working = {name: rec for name, rec in agents.load(session).items()
               if not name.startswith("_") and rec["role"] == "executor" and rec["alive"] and rec.get("cur") in results}
    waits = {name: entry for name, entry in fs["settle_wait"].items() if name in working}
    fs["settle_wait"] = waits
    for name, rec in working.items():
        turn = [rec.get("directive"), rec.get("seen")]
        deadline = waits.get(name)
        if not deadline or deadline["turn"] != turn:
            waits[name] = {"turn": turn, "until": now + STALE_S}
        elif now >= deadline["until"]:
            waits.pop(name)
            out += _done(session, fs, name, None, settled=settled)
    return out


def _report(session, fs):
    if busy_count(session):
        return []
    now = time.time()
    if not fs["reported"]:
        fs["reported"] = True
        return [_run(session, "5", "Every case has a result: write the report. Note first (oqa note --case CASE) any lesson in the agents' reports that was not noted.", "report")]
    owed = knowledge_flow.pending(session)
    if not owed:
        return [_run(session, "5", "Nothing is owed: close the session.", "report")]
    if owed.startswith(("The knowledge summary was not made", "The knowledge summary is being drafted")):
        for name, rec in agents.load(session).items():
            if name.startswith("_") or rec["role"] != "digest" or not rec["alive"]:
                continue
            seen = rec.get("seen")
            if now - (seen or rec["spawned"]) < (claims.LEASE_S if seen else STALE_S):
                return []
            _done(session, fs, name, None)
        if fs.get("digest_failures", 0) >= MAX_DIGEST_FAILURES:
            question = "The knowledge summary agent stopped without submitting a draft twice. Fix the issue and answer on the dashboard to retry."
            return _ask_recovery(session, "6", question, {"digest": True})
        brief = knowledge_flow.digest(session)
        if not brief:
            return [_run(session, "5", "The run left nothing to learn from: close the session.", "report")]
        agent = agents.next_id(session, "digest")
        agents.register(session, "digest", agent, directive=directives.next_id(session), cur="digest")
        return [_issue(session, "spawn_agent", "digest", agent, None, "digest", "6", "The knowledge summary is owed: one agent drafts it.", "Draft the knowledge summary", brief=brief)]
    return [_ask(session, "6", "Only the user saves or skips the knowledge summary.", "Ask the user to edit and save (or skip) the knowledge summary on the dashboard.", ("wait",))]


# --- Execute ---------------------------------------------------------------------------------
def _execute(session, fs):
    session.reconcile_queue()
    if session.state()["phase"] != "EXECUTE":
        return []
    strategy, items = operation_plans.approved(session)
    out = []
    _expire(session, fs)
    order = strategy["order"]
    plans = operation_plans.current(session, items)
    hold = _hold(session, fs, plans)
    out += _planner(session, fs, order, items, plans)
    plans = operation_plans.current(session, items)
    out += _executors(session, fs, order, items, plans, hold)
    if not out:
        out += _ask_needs(session, fs, order, plans, hold)
    return out


def _hold(session, fs, plans):
    """Cases whose planner found something only the user can decide (a missing file, a role, a trade-off) and that the user has not answered yet. They wait; every other
    case goes on."""
    results = session.state()["results"]
    return {case for case, plan in plans.items() if case not in results and case not in fs["asked"] and plan.get("needs_user")}


def _stuck(session, fs):
    results = session.state()["results"]
    return {case for case, count in fs.get("lost", {}).items() if count >= MAX_LOST_PER_CASE and case not in results}


def _ask_recovery(session, step, question, recovery):
    session.ask(question, recovery=recovery)
    return [_ask(session, step, "The session needs the user's input.", question)]


def _ask_needs(session, fs, order, plans, hold):
    """Ask the user about the held cases, ONCE for all of them, and only when nothing else can run: a pending question stops every worker, so it must not come while
    other cases still have work."""
    stuck = _stuck(session, fs)
    unplanned = operation_plans.pending(session, order, plans)
    planner_stuck = bool(unplanned and fs.get("empty_windows", 0) >= MAX_EMPTY_WINDOWS)
    if not (hold or stuck or planner_stuck) or busy_count(session) or flow_pending(session, plans, hold | stuck, planner_stuck):
        return []
    lines = [f"[{case}] {q}" for case in sorted(hold) for q in plans[case]["needs_user"]]
    lines.extend(f"[{case}] Three executors stopped without a result. Fix the issue and answer to retry the case." for case in sorted(stuck))
    if planner_stuck:
        lines.append("The planner returned three times without a plan. Fix the issue and answer to retry planning.")
    return _ask_recovery(session, "4.1", "\n".join(lines),
                         {"cases": sorted(stuck), "planner": planner_stuck, "held": sorted(hold)})


def flow_pending(session, plans, hold, planner_stuck=False):
    """True while a case other than the held ones still has something to do: it is waiting for its plan, or has one and could be given to an executor."""
    strategy, _ = operation_plans.approved(session)
    unplanned = set(operation_plans.pending(session, strategy["order"], plans)) - hold
    lease = operation_plans.lease_of(session)
    if lease and unplanned.intersection(lease.get("cases") or []):
        return True                                                    # the planner is still working on a case of its window
    if not planner_stuck and unplanned:
        return True
    return any(c in plans for c in claims.free_cases(session) if c not in hold)


def _priority(session, order):
    free = claims.free_cases(session)
    return free + [c for c in order if c not in free]


def _planner(session, fs, order, items, plans):
    results = session.state()["results"]
    lease = operation_plans.lease_of(session)
    if lease or not operation_plans.pending(session, order, plans):
        return []
    if fs.get("empty_windows", 0) >= MAX_EMPTY_WINDOWS:
        return []
    held = claims.table(session)
    waiting = len([c for c in plans if c not in results and not held.get(c, {}).get("fresh")])
    window = max(1, claims.max_workers() + scheduler.LOOKAHEAD - waiting)     # keep (slots + 1) plans ready ahead of the executors, no more: later cases are planned while these run
    token, cases = operation_plans.assign(session, limit=window, priority=_priority(session, order))
    if not token:
        return []
    note = _notes_text(session)
    reg = agents.load(session)
    idle = agents.idle(session, "planner")
    if idle:
        agent = idle[0][0]
        agents.give(session, agent, directives.next_id(session), "window")
        return [_issue(session, "message_agent", "planner", agent, None, "planner", "4.1", f"The planner is idle: {len(cases)} more case(s) to prepare ahead of the executors.",
                       "Next cases for the planner", "Plan the next cases", cases=", ".join(cases), token=token, notes=note)]
    if any(rec["role"] == "planner" and rec["alive"] and rec["cur"] for name, rec in reg.items() if not name.startswith("_")):
        operation_plans.release(session, token)                # a planner is still working a window the lease no longer covers: wait for it
        return []
    agent = agents.next_id(session, "planner")
    agents.register(session, "planner", agent, directive=directives.next_id(session), cur="window")
    return [_issue(session, "spawn_agent", "planner", agent, None, "planner", "4.1", f"{len(cases)} case(s) have no plan yet and no planner is working: start it, it runs ahead of the executors.",
                   "Plan the cases ahead of the executors", cases=", ".join(cases), token=token, notes=note)]


def _executors(session, fs, order, items, plans, hold=frozenset()):
    state = session.state()
    cap = claims.max_workers()
    held = claims.table(session)
    busy = busy_count(session, held)
    registry = agents.load(session)
    idle = agents.idle(session, "executor")
    life = scheduler.life()
    profiles = {case: scheduler.profile_of(case, items[case], plans.get(case), claims._difficulty(items[case])) for case in items}
    workers = [(name, [profiles[c] for c in rec["done"] if c in profiles]) for name, rec in idle]
    remaining = [c for c in order if c not in state["results"]]
    for name in scheduler.retire(workers, life, bool(remaining)):
        agents.update(session, name, alive=False)
    workers = [(name, history) for name, history in workers if name not in scheduler.retire(workers, life, bool(remaining))]
    stuck = _stuck(session, fs)
    ready = [(c, profiles[c]) for c in claims.free_cases(session) if c in plans and c not in state["results"] and c not in hold and c not in stuck]
    avoid = {case: set(names) for case, names in fs["avoid"].items()}
    out = []
    for case, worker, why in scheduler.choose(ready, workers, busy, cap, life, avoid):
        agent = worker or agents.next_id(session, "executor")
        native = not live._open_attempt(session, case) and planned_run.dispatchable(session, case, items[case], plans[case])
        if not settle.lease(session, case, agent):
            continue
        packet = case_context.build(session, case)
        packet["operation_plan"] = plans[case]
        packet = json.dumps(packet, ensure_ascii=False, indent=2)
        if worker is None:
            agents.register(session, "executor", agent, directive=directives.next_id(session), cur=case)
            out.append(_issue(session, "spawn_agent", "executor", agent, case, "executor_catalog" if native else "executor", "4.2",
                              f"{case} has an approved plan and a free slot; {why}.", f"Run {case}", packet=packet))
        else:
            previous = (registry[agent]["done"] or ["your previous case"])[-1]
            mode = (f"Run it with the catalog: oqa planned --cases {case} --agent {agent}" if native
                    else f"Browser mode: follow the packet's plan step by step in the browser, as in your first instruction.")
            agents.give(session, agent, directives.next_id(session), case)
            out.append(_issue(session, "message_agent", "executor", agent, case, "executor_next", "4.2", f"{case} goes to {agent}: {why}.",
                              f"Next case {case}", f"Next case {case}", previous=previous, mode=mode, packet=packet))
    if out:
        out[0]["capacity"] = {"cap": cap, "busy": busy + len(out), "agent_cases": life}
    return out


MAX_EMPTY_WINDOWS = 3          # windows in a row in which the planner submitted nothing: stop sending it more
MAX_LOST_PER_CASE = 3        # agents that failed on one case: after this many it is not given to another (a loop would spend tokens for nothing); the user decides
MAX_DIGEST_FAILURES = 2


def _lose(session, fs, name, rec, reason):
    if rec["role"] == "executor" and rec.get("cur"):
        fs.setdefault("lost", {})[rec["cur"]] = fs.get("lost", {}).get(rec["cur"], 0) + 1
    agents.update(session, name, alive=False, cur=None, awaiting=None)
    events.append(session.dir, "agent_lost", agent=name, reason=reason)
    if rec["role"] == "executor" and rec.get("cur"):
        claims.release(session, rec["cur"], missing_ok=True, agent=name)
        fs["avoid"].setdefault(rec["cur"], [])
        if name not in fs["avoid"][rec["cur"]]:
            fs["avoid"][rec["cur"]].append(name)
    if rec["role"] == "planner":
        _close_planner_window(session, fs)


def _close_planner_window(session, fs):
    lease = operation_plans.lease_of(session, include_expired=True)
    if lease:
        _, items = operation_plans.approved(session)
        planned = operation_plans.current(session, items)
        empty = not any(case in planned for case in lease.get("cases") or [])
        fs["empty_windows"] = fs.get("empty_windows", 0) + 1 if empty else 0
        operation_plans.release(session, lease["token"])


def _expire(session, fs):
    """Agents that never started the work they were sent, or went quiet on a case: free what they hold so the next oqa next gives it to someone else."""
    now, state = time.time(), session.state()
    table = claims.table(session)
    for name, rec in agents.load(session).items():
        if name.startswith("_") or not rec["alive"]:
            continue
        if rec["role"] == "executor" and rec.get("cur") in state["results"]:
            continue  # the verdict is recorded and the turn is settled separately
        waiting = rec.get("awaiting")
        if waiting and now - waiting["at"] > STALE_S:
            _lose(session, fs, name, rec, "it ran no oqa command after it was sent work: the directive was not carried out")
        elif rec["role"] == "executor" and rec.get("cur"):
            held = table.get(rec["cur"])
            if not held or held["agent"] != name or not held["fresh"]:
                _lose(session, fs, name, rec, "no activity on its case for too long")
        elif rec["role"] == "planner" and rec.get("cur") and not operation_plans.lease_of(session):
            _lose(session, fs, name, rec, "the planner window expired")


def _idle_is_current(session, fs, event):
    agent = event["agent"]
    rec = agents.get(session, agent) or {}
    if not rec.get("alive") or not rec.get("cur"):
        return False
    directive = event.get("directive")
    if directive and rec.get("directive"):
        return directive == rec["directive"] and directive != fs["settled_turns"].get(agent)
    return event["ts"] > fs["idle_handled"].get(agent, "")


def _apply_recovery(fs, recovery):
    fs["asked"].extend(recovery.get("held", []))
    for case in recovery.get("cases", []):
        fs["lost"].pop(case, None)
        fs["noverdict"].pop(case, None)
    if recovery.get("planner"):
        fs["empty_windows"] = 0
    if recovery.get("digest"):
        fs["digest_failures"] = 0


def _drain_idle(session, fs, settled):
    """What happened since the last oqa next: agents the SubagentStop hook saw finish a turn (handled like --done, so a coordinator that forgets does not strand a case)
    and the user's requests on the dashboard to rewrite scripts."""
    log = events.read(session.dir)
    out = []
    for event in log[fs["cursor"]:]:
        if event["kind"] == "agent_idle" and _idle_is_current(session, fs, event):
            out += _done(session, fs, event["agent"], None, stamp=event["ts"], directive=event.get("directive"), settled=settled)
        elif event["kind"] == "regenerate_requested":
            out += _regenerate(session, event["case"])
        elif event["kind"] == "answered" and event.get("recovery"):
            _apply_recovery(fs, event["recovery"])
    fs["cursor"] = len(log)
    return out


def _regenerate(session, case):
    """The user asked on the dashboard for generic scripts: one agent per case writes it (the brief says how it submits and what comes back)."""
    from . import generalize

    state = session.state()
    if state["phase"] not in ("EXECUTE", "REPORT"):
        return []
    order = (read_json(session.dir / "strategy.json") or {}).get("order", [])
    cases = [c for c in order if live.script_file(session, c).is_file() and (state["results"].get(c) or {}).get("status") == "PASS"] if case == "all" else [case]
    out = []
    for target in cases:
        try:
            brief = generalize.brief(session, target, attempts=3)
        except GateError:
            continue
        agent = agents.next_id(session, "executor")
        agents.register(session, "executor", agent)
        out.append(_issue(session, "spawn_agent", "executor", agent, target, "regenerate", "4.4", f"The user asked for a generic script of {target}.", f"Rewrite the script of {target}", brief=brief))
    return out


def _done(session, fs, agent, report_file, stamp=None, directive=None, settled=None):
    """An agent finished its turn. A planner gives its window back. An executor's case is settled by facts (settle.outcome) and the agent gets its next work or is released."""
    record = agents.get(session, agent)
    if record is None:
        raise GateError(f"{agent} is not an agent of this session. Agents issued: {', '.join(n for n in agents.load(session) if not n.startswith('_')) or 'none'}.")
    turn = record.get("directive")
    current = (record["alive"] and record.get("cur") and (not directive or not turn or directive == turn)
               and (not turn or fs["settled_turns"].get(agent) != turn))
    case = record.get("cur") if current else None
    if report_file:
        try:
            text = Path(report_file).expanduser().read_text(encoding="utf-8-sig").strip()
        except OSError as error:
            raise GateError(f"Could not read the report file: {error}") from error
        if text:
            claims.add_note(session, agent, "report: " + text[:3000], case if case and case != "window" else "")
    if not current:
        return []
    fs["idle_handled"][agent] = stamp or time.strftime("%Y-%m-%d %H:%M:%S")
    if turn:
        fs["settled_turns"][agent] = turn
    if record["role"] == "planner":
        _close_planner_window(session, fs)
        agents.update(session, agent, cur=None, awaiting=None)
        return []
    if record["role"] == "digest":
        agents.update(session, agent, cur=None, alive=False, awaiting=None)
        draft = knowledge_flow.current(session)
        if draft is None or draft["status"] == "drafting":
            fs["digest_failures"] = fs.get("digest_failures", 0) + 1
        else:
            fs["digest_failures"] = 0
        return []
    result = settle.outcome(session, case, agent, fs["repairs"].get(case, 0), fs["reopens"].get(case, 0))
    kind = result["kind"]
    if settled is not None:
        settled.append({"case": case, "agent": agent, "kind": kind, "text": result["text"]})
    if kind == "no_verdict":
        fs["noverdict"][case] = fs["noverdict"].get(case, 0) + 1
        held = claims.table(session).get(case)
        if fs["noverdict"][case] == 1 and held and held["fresh"]:
            agents.give(session, agent, directives.next_id(session), case)
            return [_issue(session, "message_agent", "executor", agent, case, "executor_next", "4.3", result["text"] + " Ask it to finish: close the case or report why it cannot.",
                           f"Finish {case}", f"Finish {case}", previous=case, mode=f"You stopped before closing {case}. Continue it now and close it with oqa live end, or tell main why you cannot.",
                           packet="(the packet you already have)")]
        _lose(session, fs, agent, record, f"stopped twice without a result for {case}")
        events.append(session.dir, "executor_exited", case=case)
        return []
    if kind == "repair":
        fs["repairs"][case] = fs["repairs"].get(case, 0) + 1
        agents.give(session, agent, directives.next_id(session), case)
        return [_issue(session, "message_agent", "executor", agent, case, "repair", "4.3", result["text"], f"Fix the script of {case}", f"Fix the script of {case}",
                       problem=result["problem"], script=live.script_file(session, case))]
    if kind == "reopened":
        fs["reopens"][case] = fs["reopens"].get(case, 0) + 1
        fs["avoid"].setdefault(case, [])
        if agent not in fs["avoid"][case]:
            fs["avoid"][case].append(agent)
    agents.finish_case(session, agent, case)
    return []


# --- what the flow knows, for the answer and for the hooks ------------------------------------------------
def view(session):
    """Where every case is: pipeline {case: stage}, waiting_on {case: why}, orphans [case]. Empty when the session is not executing."""
    state = session.state()
    if state["phase"] != "EXECUTE":
        return {}
    try:
        strategy, items = operation_plans.approved(session)
    except GateError:
        return {}
    fs = _fs(session)
    plans = operation_plans.current(session, items)
    held = claims.table(session)
    lease = operation_plans.lease_of(session)
    cap = claims.max_workers()
    busy = busy_count(session, held)
    stuck = _stuck(session, fs)
    pipeline, waiting, orphans = {}, {}, []
    for case in strategy["order"]:
        result = state["results"].get(case)
        if result:
            pipeline[case] = "pass" if result["status"] == "PASS" else "fail" if result["status"] == "FAIL" else "blocked"
            continue
        if held.get(case, {}).get("fresh"):
            pipeline[case] = "repair" if fs["repairs"].get(case) and case in state["results"] else "executing"
            continue
        parents = [d for d in items[case].get("depends_on") or [] if state["results"].get(d, {}).get("status") != "PASS"]
        if case in stuck:
            pipeline[case] = "asking"
            waiting[case] = "the user's answer before retrying the case"
        elif case in plans:
            pipeline[case] = "asking" if plans[case].get("needs_user") and case not in fs["asked"] else "planned"
            waiting[case] = ("the user's answer (asked once everything else has run)" if pipeline[case] == "asking" else
                             f"{parents[0]} must PASS first" if parents else (f"all {cap} executor slots are busy" if busy >= cap else ""))
        elif lease and case in (lease.get("cases") or []):
            pipeline[case] = "planning"
        else:
            pipeline[case] = "todo"
            waiting[case] = ("the user's answer before retrying planning" if fs.get("empty_windows", 0) >= MAX_EMPTY_WINDOWS
                             else "the planner's next window")
        if not waiting.get(case) and pipeline[case] in ("planned", "asking"):
            orphans.append(case)
    return {"pipeline": pipeline, "waiting_on": {c: w for c, w in waiting.items() if w}, "orphans": orphans,
            "capacity": {"cap": cap, "busy": busy, "agent_cases": scheduler.life()}}


def actionable(session):
    """For the Stop hook: reasons the coordinator must run oqa next now (empty when it may stop: everything is with an agent or the user)."""
    state = session.state()
    if state.get("stopped") or state["waiting"] or state["phase"] == "DONE":
        return []
    reasons, now = [], time.time()
    for name, rec in agents.load(session).items():
        if not name.startswith("_") and rec["alive"] and rec.get("awaiting") and now - rec["awaiting"]["at"] > 20:
            reasons.append(f"directive {rec['awaiting']['directive']} was not carried out: {name} has not started")
    log = events.read(session.dir)
    fs = _fs(session)
    if any(e["kind"] == "regenerate_requested" or (e["kind"] == "agent_idle" and _idle_is_current(session, fs, e))
           for e in log[fs["cursor"]:]):
        reasons.append("an agent has reported or the user asked for something: run oqa next")
    if state["phase"] == "REPORT":
        if not busy_count(session) or not fs["settle_wait"] or any(
                entry["until"] <= now for entry in fs["settle_wait"].values()):
            reasons.append("every case has a result: run oqa next")
    if state["phase"] == "EXECUTE":
        try:
            strategy, items = operation_plans.approved(session)
        except GateError:
            return reasons
        plans = operation_plans.current(session, items)
        held = claims.table(session)
        busy = busy_count(session, held)
        hold = _hold(session, fs, plans)
        stuck = _stuck(session, fs)
        ready = [c for c in claims.free_cases(session) if c in plans and c not in hold and c not in stuck]
        if ready and busy < claims.max_workers():
            reasons.append(f"{len(ready)} case(s) have a plan and a free slot: {', '.join(ready[:5])}")
        pending = operation_plans.pending(session, strategy["order"], plans)
        if pending and not operation_plans.lease_of(session) and fs.get("empty_windows", 0) < MAX_EMPTY_WINDOWS:
            reasons.append("cases have no plan and no planner is working")
        elif not busy and not ready and (stuck or hold or (pending and not operation_plans.lease_of(session))):
            reasons.append("cases may need the user's input: run oqa next")
    return reasons
