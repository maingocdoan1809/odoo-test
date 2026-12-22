"""Run selected cases in workbook order, keeping one browser for scripts and AI control."""
from .. import home, session
from ..browser import client
from ..errors import OqaError
from ..recipe import check
from . import drive
from .engine import PASS, PAUSED, RUNNING, STOPPED, CaseRun, drive_request, new_state, result_of
from .executor import DaemonExecutor
from ..home import Journal


def browser_name(sid):
    return f"run-{sid}"


def approved(folder, analysis, only=None):
    """Return (case, script or None) pairs in analysis order, plus any scripts changed after approval.

    A case with a script runs it (hybrid): the recipe is approved and unchanged. A confirmed case whose script was never approved is approved
    here when it is structurally sound, because the user's confirmation is their go-ahead. A case with no script is not left out: the AI drives
    it. Only a recipe that changed after its approval is refused, and named, so the freeze means something.
    """
    approval = home.read_json(folder / "approval.json", {"digests": {}})
    digests = approval["digests"]
    chosen = session.confirmed(folder)
    rows, left_out = [], {}
    in_scope = set(session.scope(folder, analysis))
    for case in analysis["cases"]:
        if case["id"] not in in_scope or (only and case["id"] != only):
            continue
        recipe = home.read_json(folder / "recipes" / f"{case['id']}.json")
        if recipe and case["id"] not in digests and chosen is not None and case["id"] in chosen and not check.problems(recipe, case):
            digests[case["id"]] = check.digest(recipe)
            home.write_json(folder / "approval.json", approval)
        if not recipe or case["id"] not in digests:
            rows.append((case, None))
        elif check.digest(recipe) != digests[case["id"]]:
            left_out[case["id"]] = f"The recipe of {case['id']} changed after it was approved. Check it and approve again: oqa recipe approve SESSION"
        else:
            rows.append((case, recipe))
    if only and left_out:
        raise OqaError(left_out[only])
    if not rows:
        raise OqaError("Nothing to run. " + (" ".join(left_out.values()) or "No ready case in this session."))
    return rows, left_out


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
            for target in (path, folder / "results" / path.name, session.request_file(folder, path.stem)):
                target.unlink(missing_ok=True)
            cleared.append(path.stem)
    return cleared


def run(sid, folder, meta, analysis, only=None, headed=False, resume=False, report=print):
    """Run every approved case that has no final result yet. Returns ({case_id: result}, {case id: why it was left out}).
    Stops at the first paused case. A case left out is not tested: the session is not complete until it is."""
    cases, left_out = approved(folder, analysis, only)
    if left_out:
        report(f"Not run ({len(left_out)}): " + ", ".join(left_out) + ". Their recipe changed after approval.")
    name = browser_name(sid)
    fresh = not client.alive(client.meta(name))                     # a new browser has none of the screens a half-done case left open
    client.start(name, meta["workspace"], meta["env"], meta["profile"], headed)
    executor = DaemonExecutor(name, folder)
    journal = Journal(folder / "journal.jsonl")
    stop_flag = folder / "stop"
    results = {}
    button_fixes = []
    # Only cases with an agent patch can teach a correction. Most sessions never have one.
    for path in (folder / "repair").glob("*.patch.applied.json"):
        previous = home.read_json(session.state_file(folder, path.name.removesuffix(".patch.applied.json"))) or {}
        if previous.get("status") == PASS:
            button_fixes.extend(previous.get("button_fixes", []))
    for case, recipe in cases:
        path = session.state_file(folder, case["id"])
        state = home.read_json(path) or new_state()
        if state["status"] not in (RUNNING, PAUSED):
            results[case["id"]] = home.read_json(folder / "results" / f"{case['id']}.json")
            continue
        executor.case = case["id"]
        if (state.get("paused") or {}).get("mode") == "drive":
            results[case["id"]] = result_of(case, state)
            return results, left_out
        if recipe is None:
            if stop_flag.exists():
                state.update(status=STOPPED, reason="stopped by the user")
                results[case["id"]] = result_of(case, state)
                home.write_json(path, state)
                home.write_json(folder / "results" / f"{case['id']}.json", results[case["id"]])
                break
            request = drive_request(case, executor)
            state, result = drive.waiting(case, request)
            home.write_json(path, state)
            home.write_json(session.request_file(folder, case["id"]), request)
            journal.add("paused", case=case["id"], command="drive", mode="drive")
            report(f"case {case['id']}: no script, waiting for the AI to drive it")
            results[case["id"]] = result
            return results, left_out
        run_case = CaseRun(case, recipe, executor, journal, state, lambda s=state, p=path: home.write_json(p, s), stop_flag.exists,
                           button_fixes=button_fixes)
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
        if fresh and state["cursor"]:
            journal.add("restart", case=case["id"], reason="the browser was closed", cursor=state["cursor"])
            state.update({**new_state(), "patches": state["patches"], "repairs": state["repairs"]})
        report(f"case {case['id']}: running")
        result = run_case.run()
        if result["status"] == PASS:
            button_fixes.extend(state.get("button_fixes", []))
        home.write_json(folder / "results" / f"{case['id']}.json", result)
        results[case["id"]] = result
        report(f"case {case['id']}: {result['status']}" + (f" ({result['reason']})" if result["reason"] and result["status"] != PASS else ""))
        if result["status"] == PAUSED:
            home.write_json(session.request_file(folder, case["id"]), result["paused"])
            return results, left_out
    return results, left_out
