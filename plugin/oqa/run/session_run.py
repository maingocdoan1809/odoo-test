"""Run the approved cases of a session, in order, in one browser. Pause for a repair, resume from the saved state."""
from .. import home, session
from ..browser import client
from ..errors import OqaError
from ..recipe import check
from . import drive
from .engine import PASS, PAUSED, RUNNING, CaseRun, new_state
from .executor import DaemonExecutor
from ..home import Journal


def browser_name(sid):
    return f"run-{sid}"


def approved(folder, analysis, only=None):
    """([(case, recipe)] to run as a script, [case] the AI drives, {case id: why not}) for the cases in scope.

    A case with a script runs it (hybrid): the recipe is approved and unchanged. A confirmed case whose script was never approved is approved
    here when it is structurally sound, because the user's confirmation is their go-ahead. A case with no script is not left out: the AI drives
    it. Only a recipe that changed after its approval is refused, and named, so the freeze means something.
    """
    approval = home.read_json(folder / "approval.json", {"digests": {}})
    digests = approval["digests"]
    chosen = session.confirmed(folder)
    rows, driven, left_out = [], [], {}
    in_scope = set(session.scope(folder, analysis))
    for case in analysis["cases"]:
        if case["id"] not in in_scope or (only and case["id"] != only):
            continue
        recipe = home.read_json(folder / "recipes" / f"{case['id']}.json")
        if recipe and case["id"] not in digests and chosen is not None and case["id"] in chosen and not check.problems(recipe, case):
            digests[case["id"]] = check.digest(recipe)
            home.write_json(folder / "approval.json", approval)
        if not recipe or case["id"] not in digests:
            driven.append(case)
        elif check.digest(recipe) != digests[case["id"]]:
            left_out[case["id"]] = f"The recipe of {case['id']} changed after it was approved. Check it and approve again: oqa recipe approve SESSION"
        else:
            rows.append((case, recipe))
    if only and left_out:
        raise OqaError(left_out[only])
    if not rows and not driven:
        raise OqaError("Nothing to run. " + (" ".join(left_out.values()) or "No ready case in this session."))
    return rows, driven, left_out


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
    """Run every approved case that has no final result yet. Returns ({case_id: result}, {case id: why it was left out}).
    Stops at the first paused case. A case left out is not tested: the session is not complete until it is."""
    cases, driven, left_out = approved(folder, analysis, only)
    if left_out:
        report(f"Not run ({len(left_out)}): " + ", ".join(left_out) + ". Their recipe changed after approval.")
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
                return results, left_out
            try:
                run_case.resume(patch)
            except ValueError as error:
                journal.add("patch-rejected", case=case["id"], reason=str(error))
                home.write_json(folder / "repair" / f"{case['id']}.rejected.json", {"reason": str(error)})
                results[case["id"]] = run_case.result()
                return results, left_out
        report(f"case {case['id']}: running")
        result = run_case.run()
        home.write_json(folder / "results" / f"{case['id']}.json", result)
        results[case["id"]] = result
        report(f"case {case['id']}: {result['status']}" + (f" ({result['reason']})" if result["reason"] and result["status"] != PASS else ""))
        if result["status"] == PAUSED:
            home.write_json(folder / "repair" / f"{case['id']}.request.json", result["paused"])
            return results, left_out
    return drive_cases(folder, driven, executor, journal, results, left_out, report)


def drive_cases(folder, driven, executor, journal, results, left_out, report):
    """Cases without a script: the first one without a result pauses the run for the AI. A recorded one is already final."""
    for case in driven:
        path = state_file(folder, case["id"])
        state = home.read_json(path)
        if state and state["status"] not in (RUNNING, PAUSED):
            results[case["id"]] = home.read_json(folder / "results" / f"{case['id']}.json")
            continue
        executor.case = case["id"]
        request = (state or {}).get("paused") or drive.ask(case, executor)
        state, result = drive.waiting(case, request)
        home.write_json(path, state)
        home.write_json(folder / "repair" / f"{case['id']}.request.json", request)
        journal.add("paused", **{k: v for k, v in request.items() if k not in ("testcase", "controls")})
        report(f"case {case['id']}: no script, waiting for the AI to drive it")
        results[case["id"]] = result
        return results, left_out
    return results, left_out
