"""What oqa checks by itself when an executor says it is done with a case: the facts a model does not need to judge. A PASS must replay from its saved script; a first
FAIL/BLOCKED/PENDING that the facts blame on leftover data is reopened once, for a different worker. Used by oqa next --done."""
from . import claims, dispatch_requests, events, live, record_names, workspace
from .state import GateError

STALE_WORDS = ("stale", "pre-existing", "preexisting", "leftover", "left over", "earlier run", "previous run", "already exists", "extra row", "reused", "old record", "from a previous", "cũ", "lượt trước", "có sẵn")
REPLAY_HINT = ("The live run passed but its saved script does not replay: {problem} Every navigation and click the next step depends on must be recorded "
               "(act run-code with record=true), never an unrecorded click, and no record id in a URL. Redo the case and record the complete path.")


MAX_SCRIPT_REPAIRS = 2          # the executor that ran the case fixes its script this many times (3 replays each); then the verdict stands and Replay shows FAIL


def _flat(text, limit):
    return " ".join(str(text).split())[:limit]


def stale_fixture_keys(session, case):
    """Fixture keys this case used that are not this run's own (a fixed name finds what an earlier run left, with its old links and extra rows)."""
    prefix = workspace.load(session.ws)["test_prefix"]
    return sorted({e["key"] for e in events.read(session.dir) if e.get("case") == case and e["kind"] in ("fixture_prepared", "data_created")
                   and isinstance(e.get("key"), str) and not record_names.owns(session, e["key"], prefix, case)})


def audit_facts(session, case, verdict):
    """The part of the environment check that needs no judgement: fixtures that are not this run's own, a conclusion that blames leftover data. The reason to reopen, or None."""
    keys = stale_fixture_keys(session, case)
    if keys:
        return f"The case used fixture keys that are not unique to this run ({', '.join(keys[:3])}), so it may have found records an earlier run left. Rerun with keys from fixture(action=key)."
    reason = verdict.get("reason") or ""
    if verdict["status"] != "FAIL" and any(word in reason.lower() for word in STALE_WORDS):
        return f"The conclusion blames data left in the environment ({reason[:200]}). Rerun with fresh run-owned records and filter by this run's keys; do not ask the user to clean up."
    return None


def replay_check(session, case):
    """After a PASS: run the saved script again (headless, fast) so that Replay PASS/FAIL is a fact the dashboard shows. What failed, or None."""
    try:
        live.replay(session, case, headed=False, fast=True)
        return None
    except GateError as error:
        return str(error)


def reopen(session, case, note, reason=None):
    """Put the note in the shared notes and reopen the case for a new worker. The GateError text when it could not be reopened, else None."""
    claims.add_note(session, "coordinator", note, case)
    try:
        live.recover(session, case, reason or note)
    except GateError as error:
        return str(error)
    return None


def lease(session, case, agent):
    """Hold the case for the agent; a dashboard request for the case is accepted at the same time. True when the case was leased."""
    leased, _ = claims.claim(session, agent, case)
    if not leased:
        return False
    if live._open_attempt(session, case):
        try:
            live.handover(session, case, "The previous worker's claim expired or was released.", to=agent)
        except GateError:
            claims.release(session, case, missing_ok=True)
            raise
    if case in dispatch_requests.pending(session):
        dispatch_requests.resolve(session, case, "accepted", worker=agent)
    return True


def outcome(session, case, agent, repairs, reopens):
    """Settle what the executor left. Returns {"kind": ..., "text": ...}:
    no_verdict  the executor stopped without closing the case
    ok          nothing to do (the verdict stands)
    repair      PASS whose script does not replay: the same executor fixes the script (problem says what failed)
    reopened    the case was reopened for a different worker (text says why)
    kept        a problem remains but nothing more can be done: the verdict stands (text says why)"""
    state = session.state()
    verdict = state["results"].get(case)
    if not verdict:
        return {"kind": "no_verdict", "text": f"{case} has no result: {agent} stopped before oqa live end."}
    if state["phase"] not in ("EXECUTE", "REPORT", "DONE") or state.get("stopped") or state.get("waiting"):
        return {"kind": "ok", "text": f"{case} is {verdict['status']}; the session is not running cases now, so nothing was reopened."}
    if verdict["status"] == "PASS":
        if not live.script_file(session, case).is_file():
            return {"kind": "ok", "text": f"{case} PASS (no saved script to replay)."}
        problem = replay_check(session, case)
        if not problem:
            return {"kind": "ok", "text": f"{case} PASS and its saved script replays."}
        if repairs < MAX_SCRIPT_REPAIRS:
            return {"kind": "repair", "problem": _flat(problem, 600), "text": f"{case} passed live but its saved script does not replay: {_flat(problem, 300)}"}
        return {"kind": "kept", "text": f"{case} PASS kept; its script does not replay after {repairs} repair(s) ({_flat(problem, 200)}). The live result and pictures stand and Replay shows FAIL: "
                                         "running the whole case again would cost far more than the script is worth, so the user decides (dashboard: regenerate the script, or run the case again)."}
    if verdict.get("category") == "automation":
        attempt = next((event for event in reversed(events.read(session.dir)) if event["kind"] == "attempt_finished" and event["case"] == case), {})
        if attempt.get("runner") == "planned" and reopens < 1:
            error = reopen(session, case, "The catalog runner hit an automation problem. Execute the approved steps in the browser instead.")
            return {"kind": "kept" if error else "reopened", "text": f"{case}: {error}" if error else f"{case} reopened for a browser executor."}
    reason = audit_facts(session, case, verdict)
    if reason and reopens < 1:
        error = reopen(session, case, reason)
        if not error:
            return {"kind": "reopened", "text": f"{case} {verdict['status']} looks environmental: reopened once for a new worker."}
    return {"kind": "ok", "text": f"{case} {verdict['status']} kept: the fact checks found no leftover-data cause."}
