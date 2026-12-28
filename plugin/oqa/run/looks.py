"""Pictures the AI judges after the run, all at once: `oqa run SESSION --looks` lists them, `--judge FILE` stores the answers.

A script reaches a step only an eye can judge (a layout, an ellipsis), takes the picture and goes on. No browser waits for the AI.
"""
import time

from .. import home, session
from ..errors import OqaError
from .engine import BLOCKED, FAIL, LOOK, PASS, PAUSED, result_of, verdict


def first_pause(pauses):
    """What the agent should do first: a case that keeps a browser, then one set aside, and the pictures last, all in one go."""
    return min(pauses, key=lambda p: 2 if p.get("mode") == "look" else 1 if p.get("aside") else 0, default=None)


def give_up(folder, analysis, reason):
    """The agent cannot judge the pictures: their steps are BLOCKED with its reason."""
    judge(folder, analysis, [{"case": r["case"], "step": r["step"], "status": BLOCKED, "actual": reason or "not judged"} for r in pending(folder)])


def waiting(folder) -> dict[str, dict]:
    """{case id: state} of the cases whose script ended and whose pictures nobody judged yet."""
    states = {p.stem: home.read_json(p) or {} for p in sorted((folder / "run-state").glob("*.json"))}
    return {case: s for case, s in states.items() if s.get("status") == PAUSED and (s.get("paused") or {}).get("mode") == "look"}


def pending(folder) -> list[dict]:
    """One row per step to judge: what is expected, what to look at, and where the pictures are."""
    return [{"case": case, "step": step["n"], "action": step["action"], "expected": step["expected"],
             "looks": [{"ask": look["ask"], "picture": str(folder / look["shot"])} for look in step["looks"]]}
            for case, state in waiting(folder).items() for step in state["steps"].values() if step["status"] == LOOK]


def judge(folder, analysis, rows) -> dict[str, str]:
    """Store the answers: [{"case", "step", "status", "actual"}]. Returns {case: final status} of the cases that are now complete."""
    states, cases = waiting(folder), {c["id"]: c for c in analysis["cases"]}
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise OqaError('Answers are [{"case": "TC-1", "step": 3, "status": "PASS", "actual": "<what the picture shows>"}]')
    problems = []
    for row in rows:
        where = f"{row.get('case')} step {row.get('step')}"
        step = states.get(row.get("case"), {}).get("steps", {}).get(str(row.get("step")))
        if not step or step["status"] != LOOK:
            problems.append(f"{where}: no picture of this step waits for an answer")
        elif row.get("status") not in (PASS, FAIL, BLOCKED):
            problems.append(f"{where}: status must be PASS, FAIL or BLOCKED")
        elif not str(row.get("actual") or "").strip():
            problems.append(f"{where}: write what the picture shows in actual")
    if problems:
        raise OqaError("Answers rejected:\n" + "\n".join(problems))
    for row in rows:
        states[row["case"]]["steps"][str(row["step"])].update(status=row["status"], actual=str(row["actual"]).strip(), judged_by="ai")
    done = {}
    for case in dict.fromkeys(row["case"] for row in rows):
        if _store(folder, cases[case], states[case]):
            done[case] = states[case]["status"]
    return done


def _store(folder, case, state) -> bool:
    steps = list(state["steps"].values())
    complete = all(s["status"] != LOOK for s in steps)
    if complete:
        found = {s["status"] for s in steps}
        status = FAIL if FAIL in found else BLOCKED if BLOCKED in found else PASS
        first = next((s for s in steps if s["status"] == status), None)
        status, reason = verdict(state, status, "" if status == PASS else f"step {first['n']}: {first['actual']}")
        state.update(status=status, paused=None, reason=reason)
        home.Journal(folder / "journal.jsonl").add("case-end", case=case["id"], status=status, reason=state["reason"], at=time.time())
    home.write_json(session.state_file(folder, case["id"]), state)
    home.write_json(folder / "results" / f"{case['id']}.json", result_of(case, state))
    return complete
