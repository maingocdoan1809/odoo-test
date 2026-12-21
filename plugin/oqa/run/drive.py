"""A case without an approved script is still tested: the AI drives the browser itself and records what the screen showed.

`oqa run` pauses at such a case (mode `drive`) and writes `repair/CASE.request.json` with the testcase and the controls on screen. The agent
works the case with `oqa browser do/snapshot/shot --name run-SESSION`, then hands in what it saw with `oqa run SESSION --case CASE --record FILE`.
"""
import time

from .. import home
from ..errors import OqaError
from .engine import BLOCKED, FAIL, PASS, PAUSED, new_state

STEP_STATUS = (PASS, FAIL, BLOCKED)


def waiting(case, request):
    """(run-state, result) of a case waiting for the AI."""
    state = {**new_state(), "status": PAUSED, "reason": request["error"], "paused": request, "driven": True}
    return state, result_of(case, state)


def result_of(case, state):
    return {"id": case["id"], "title": case["title"], "status": state["status"], "reason": state["reason"],
            "steps": [state["steps"][k] for k in sorted(state["steps"], key=int)], "paused": state.get("paused")}


def validate(case, data):
    """The steps of a record, in case order, or OqaError naming every problem."""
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
        if status not in STEP_STATUS:
            problems.append(f"step {step['n']}: status must be one of {', '.join(STEP_STATUS)}")
        elif status != BLOCKED and step["expected"] and not actual:
            problems.append(f"step {step['n']}: write what the screen shows in actual (it is compared with the expected result)")
        rows.append({"n": step["n"], "action": step["action"], "expected": step["expected"], "actual": actual or None,
                     "status": status, "shots": [str(s) for s in item.get("shots") or []], "commands": []})
    if problems:
        raise OqaError("Record rejected:\n" + "\n".join(problems))
    return rows


def record(folder, case, data):
    """Store what the AI saw as the result of the case. Returns the result."""
    state_path = folder / "run-state" / f"{case['id']}.json"
    state = home.read_json(state_path)
    if state and state["status"] in (PASS, FAIL, BLOCKED):
        raise OqaError(f"{case['id']} already has a result ({state['status']}). To test it again: oqa run SESSION --case {case['id']} --rerun")
    request = (state or {}).get("paused") or {}
    if request.get("mode") != "drive":
        raise OqaError("This case is not waiting for AI control.")
    remaining = request.get("remaining", [s["n"] for s in case["steps"]])
    rows = validate({**case, "steps": [s for s in case["steps"] if s["n"] in remaining]}, data)
    for row in rows:
        previous = state["steps"].get(str(row["n"]), {})
        row["commands"] = previous.get("commands", [])
        row["shots"] = previous.get("shots", []) + row["shots"]
    for row in rows:
        for shot in row["shots"]:
            if not (folder / shot).is_file():
                raise OqaError(f"step {row['n']}: picture {shot!r} is not in the session folder. Take it with: oqa browser shot --name run-SESSION")
    rows = request.get("completed", []) + rows
    statuses = {r["status"] for r in rows}
    status = FAIL if FAIL in statuses else BLOCKED if BLOCKED in statuses else PASS
    first = next((r for r in rows if r["status"] == status), None)
    reason = "" if status == PASS else str(data.get("reason") or (first and f"step {first['n']}: {first['actual'] or 'not tested'}") or "")
    state = {**state, "status": status, "reason": reason, "paused": None, "driven": True,
             "steps": {str(r["n"]): r for r in rows}}
    home.write_json(state_path, state)
    result = result_of(case, state)
    home.write_json(folder / "results" / f"{case['id']}.json", result)
    home.Journal(folder / "journal.jsonl").add("case-end", case=case["id"], status=status, reason=reason, driven=True, at=time.time())
    (folder / "repair" / f"{case['id']}.request.json").unlink(missing_ok=True)
    return result
