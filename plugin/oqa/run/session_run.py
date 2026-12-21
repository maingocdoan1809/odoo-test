"""Run the approved cases of a session, in order, in one browser. Pause for a repair, resume from the saved state."""
from .. import home
from ..browser import client
from ..errors import OqaError
from ..recipe import check
from .engine import PASS, PAUSED, RUNNING, CaseRun, new_state
from .executor import DaemonExecutor
from ..home import Journal


def browser_name(sid):
    return f"run-{sid}"


def approved(folder, analysis, only=None):
    """[(case, recipe)] for the ready cases, each checked against its approved digest."""
    approval = home.read_json(folder / "approval.json", {"digests": {}})["digests"]
    rows = []
    for case in analysis["cases"]:
        if case["verdict"] != "ready" or (only and case["id"] != only):
            continue
        recipe = home.read_json(folder / "recipes" / f"{case['id']}.json")
        if not recipe or case["id"] not in approval:
            raise OqaError(f"Case {case['id']} has no approved recipe. Run: oqa recipe check SESSION, then oqa recipe approve SESSION")
        if check.digest(recipe) != approval[case["id"]]:
            raise OqaError(f"The recipe of {case['id']} changed after it was approved. Check it and approve again: oqa recipe approve SESSION")
        rows.append((case, recipe))
    if not rows:
        raise OqaError("No ready case with an approved recipe to run.")
    return rows


def state_file(folder, case_id):
    return folder / "run-state" / f"{case_id}.json"


def take_patch(folder, case_id):
    """The repair the agent wrote for the paused case, or None. The file is renamed once read."""
    path = folder / "repair" / f"{case_id}.patch.json"
    patch = home.read_json(path)
    if patch is not None:
        path.replace(path.with_suffix(".applied.json"))
    return patch


def reset(folder, case_id=None):
    """Forget the results of finished cases so they run again: the named case, or every case that did not PASS. Returns the case ids."""
    cleared = []
    for path in sorted((folder / "run-state").glob("*.json")):
        state = home.read_json(path) or {}
        if (case_id and path.stem == case_id) or (not case_id and state.get("status") in ("FAIL", "BLOCKED", "STOPPED")):
            for target in (path, folder / "results" / path.name, folder / "repair" / f"{path.stem}.request.json"):
                target.unlink(missing_ok=True)
            cleared.append(path.stem)
    return cleared


def run(sid, folder, meta, analysis, only=None, headed=False, resume=False, report=print):
    """Run every case that has no final result yet. Returns {case_id: result}. Stops at the first paused case."""
    cases = approved(folder, analysis, only)
    name = browser_name(sid)
    client.start(name, meta["workspace"], meta["env"], meta["profile"], headed)
    executor = DaemonExecutor(name, folder)
    journal = Journal(folder / "journal.jsonl")
    stop_flag = folder / "stop"
    results = {}
    for case, recipe in cases:
        path = state_file(folder, case["id"])
        state = home.read_json(path) or new_state()
        if state["status"] not in (RUNNING, PAUSED):
            results[case["id"]] = home.read_json(folder / "results" / f"{case['id']}.json")
            continue
        executor.case = case["id"]
        run_case = CaseRun(case, recipe, executor, journal, state, lambda s=state, p=path: home.write_json(p, s), stop_flag.exists)
        if state["status"] == PAUSED:
            patch = take_patch(folder, case["id"]) if resume else None
            if patch is None:
                results[case["id"]] = run_case.result()
                return results
            try:
                run_case.resume(patch)
            except ValueError as error:
                journal.add("patch-rejected", case=case["id"], reason=str(error))
                home.write_json(folder / "repair" / f"{case['id']}.rejected.json", {"reason": str(error)})
                results[case["id"]] = run_case.result()
                return results
        report(f"case {case['id']}: running")
        result = run_case.run()
        home.write_json(folder / "results" / f"{case['id']}.json", result)
        results[case["id"]] = result
        report(f"case {case['id']}: {result['status']}" + (f" ({result['reason']})" if result["reason"] and result["status"] != PASS else ""))
        if result["status"] == PAUSED:
            home.write_json(folder / "repair" / f"{case['id']}.request.json", result["paused"])
            return results
    return results
