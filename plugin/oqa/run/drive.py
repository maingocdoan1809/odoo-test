"""A case without an approved script is still tested: the AI drives the browser itself and records what the screen showed.

`oqa run` pauses at such a case (mode `drive`) and writes `repair/CASE.request.json` with the testcase and the controls on screen. The agent
works the case with `oqa browser do/snapshot/shot --name BROWSER` (`browser` in the request), then hands in what it saw with `oqa run SESSION --case CASE --record FILE`.

An expected result is compared by the tool whenever it can be: `oqa browser do expect.field ... --case CASE --step N` is logged by the browser
process, and the record is checked against that log. A step without such a check is marked `judged_by: ai` in the result and the report.
"""
import json
import time

from .. import home, session
from ..errors import OqaError
from ..recipe import ops
from .engine import BLOCKED, FAIL, LOOK, PASS, PAUSED, new_state, result_of, verdict
from .executor import typed_args

STEP_STATUS = (PASS, FAIL, BLOCKED)


def waiting(case, request):
    """(run-state, result) of a case waiting for the AI."""
    state = {**new_state(), "status": PAUSED, "reason": request["error"], "paused": request, "driven": True}
    return state, result_of(case, state)


def screen_checks(folder, case_id, since):
    """{step: checks} the agent ran on this case since it took over. The last answer to the same check counts; a check that could not run is no check."""
    found, asked = {}, None
    for event in session.command_events(folder):
        if event.get("by") != "agent" or event.get("case") != case_id or event["at"] < since:
            continue
        if event["event"] == "command":
            asked = event
        elif asked and ops.is_assertion(asked["op"], asked["input"]) and (event["ok"] or event["code"] == "ASSERTION_FAILED"):
            args = typed_args(asked["input"])
            check = {"op": asked["op"], "args": args, "actual": event["actual"], "ok": event["ok"]}
            found.setdefault(asked["step"], {})[json.dumps([asked["op"], args], sort_keys=True)] = check
    return {step: list(checks.values()) for step, checks in found.items()}


def _claim_problems(step, status, actual, shots, checks):
    """Why a PASS or FAIL of a step with an expected result cannot be accepted."""
    failed = [f"{c['op']} {json.dumps(c['args'], ensure_ascii=False)} saw {c['actual']!r}" for c in checks if not c["ok"]]
    if status == PASS and failed:
        yield f"step {step['n']}: cannot be PASS, a check failed on screen: {'; '.join(failed)}"
    if not actual and not checks:
        yield f"step {step['n']}: write what the screen shows in actual (it is compared with the expected result)"
    if not shots:
        yield f"step {step['n']}: needs a picture in shots. Take it with: oqa browser shot --name run-SESSION"


def _judge(status, checks):
    """`tool` when the checks on screen lead to this very status, else `ai`."""
    return "tool" if checks and (status == PASS) == all(c["ok"] for c in checks) else "ai"


def validate(case, data, checks=None):
    """The steps of a record, in case order, or OqaError naming every problem. `checks` is what the tool compared, by step."""
    checks = checks or {}
    if not isinstance(data, dict) or not isinstance(data.get("steps"), list):
        raise OqaError('A record is {"steps": [{"n": 1, "status": "PASS", "actual": "<read from the screen>", "shots": ["evidence/..."]}], "reason": ""}')
    given = {s.get("n"): s for s in data["steps"] if isinstance(s, dict)}
    if len(given) != len(data["steps"]) or set(given) - {step["n"] for step in case["steps"]}:
        raise OqaError("Record only the remaining steps, once each. Completed script results cannot be replaced.")
    problems, rows = [], []
    for step in case["steps"]:
        item = given.get(step["n"])
        if item is None:
            problems.append(f"step {step['n']}: missing")
            continue
        status, actual = item.get("status"), str(item.get("actual") or "").strip()
        shots, seen = [str(s) for s in item.get("shots") or []], checks.get(step["n"], [])
        judged = status in (PASS, FAIL) and bool(step["expected"])
        if status not in STEP_STATUS:
            problems.append(f"step {step['n']}: status must be one of {', '.join(STEP_STATUS)}")
        elif judged:
            problems += _claim_problems(step, status, actual, shots, seen)
        rows.append({"n": step["n"], "action": step["action"], "expected": step["expected"],
                     "actual": actual or "; ".join(str(c["actual"]) for c in seen) or None,
                     "status": status, "shots": shots, "commands": [], "checks": seen, **({"judged_by": _judge(status, seen)} if judged else {})})
    if problems:
        raise OqaError("Record rejected:\n" + "\n".join(problems))
    return rows


def _inside(folder, n, shot):
    """The picture path relative to the session, whichever way the agent wrote it."""
    path = (folder / shot).resolve()
    if not shot or not path.is_file() or not path.is_relative_to(folder.resolve()):
        raise OqaError(f"step {n}: picture {shot!r} is not in the session folder. Take it with: oqa browser shot --name run-SESSION")
    return path.relative_to(folder.resolve()).as_posix()


def give_up(folder, case, reason):
    """The agent cannot get past this pause: the case is BLOCKED with its reason, so the other cases can go on. False when it is not paused."""
    state_path = session.state_file(folder, case["id"])
    state = home.read_json(state_path)
    if not state or state["status"] != PAUSED:
        return False
    status, reason = verdict(state, BLOCKED, reason or state["reason"])
    state.update(status=status, reason=reason, paused=None)
    home.write_json(state_path, state)
    home.write_json(folder / "results" / f"{case['id']}.json", result_of(case, state))
    home.Journal(folder / "journal.jsonl").add("case-end", case=case["id"], status=status, reason=reason, at=time.time())
    session.request_file(folder, case["id"]).unlink(missing_ok=True)
    session.patch_file(folder, case["id"]).unlink(missing_ok=True)
    return True


def record(folder, case, data):
    """Store what the AI saw as the result of the case. Returns the result."""
    state_path = session.state_file(folder, case["id"])
    state = home.read_json(state_path)
    if state and state["status"] in (PASS, FAIL, BLOCKED):
        raise OqaError(f"{case['id']} already has a result ({state['status']}). To test it again: oqa run SESSION --case {case['id']} --rerun")
    request = (state or {}).get("paused") or {}
    if request.get("mode") != "drive":
        raise OqaError("This case is not waiting for AI control.")
    remaining = request.get("remaining", [s["n"] for s in case["steps"]])
    checks = screen_checks(folder, case["id"], request.get("since", ""))
    rows = validate({**case, "steps": [s for s in case["steps"] if s["n"] in remaining]}, data, checks)
    for row in rows:
        previous = state["steps"].get(str(row["n"]), {})
        row["commands"] = previous.get("commands", [])
        row["shots"] = previous.get("shots", []) + row["shots"]
        if previous.get("failed_shots"):
            row["failed_shots"] = previous["failed_shots"]
    for row in rows:
        row["shots"] = [_inside(folder, row["n"], shot) for shot in row["shots"]]
    rows = request.get("completed", []) + rows
    statuses = {r["status"] for r in rows}
    status = FAIL if FAIL in statuses else BLOCKED if BLOCKED in statuses else PASS
    first = next((r for r in rows if r["status"] == status), None)
    reason = "" if status == PASS else str(data.get("reason") or (first and f"step {first['n']}: {first['actual'] or 'not tested'}") or "")
    looks = [r["n"] for r in rows if r["status"] == LOOK]
    pause = None
    if looks and status == PASS:
        status, reason = PAUSED, f"{len(looks)} picture(s) wait for the AI"
        pause = {"case": case["id"], "command": "look", "mode": "look", "error": reason, "looks": looks}
    elif looks:
        rows = [{**r, "status": "NOT_RUN"} if r["status"] == LOOK else r for r in rows]
    status, reason = verdict(state, status, reason)
    state = {**state, "status": status, "reason": reason, "paused": pause, "driven": True,
             "steps": {str(r["n"]): r for r in rows}}
    home.write_json(state_path, state)
    result = result_of(case, state)
    home.write_json(folder / "results" / f"{case['id']}.json", result)
    home.Journal(folder / "journal.jsonl").add("case-end", case=case["id"], status=status, reason=reason, driven=True, at=time.time())
    session.request_file(folder, case["id"]).unlink(missing_ok=True)
    return result
