"""Choose the cases of a session to run, run them, and put their results together."""
import signal
import threading
from contextlib import contextmanager

from .. import home, session, workspace
from ..home import Journal
from ..errors import OqaError
from ..recipe import check, origin
from .case_data import CaseData
from .data.ledger import Ledger
from .data.loader import Loader
from . import history, live
from .engine import PAUSED, RUNNING, result_of
from .pool import NoAgent, Pool


def has_failed(folder, case_id) -> bool:
    """In any run of the session, also when its result was forgotten since."""
    return any(row["event"] == "case-end" and row.get("case") == case_id and row.get("status") == "FAIL" for row in home.read_journal(folder / "journal.jsonl"))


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
            origin.remember(approval, case["id"], recipe, has_failed(folder, case["id"]))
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


def reset(folder, case_id=None):
    """Forget the results of finished cases so they run again: the named case, or every case that did not PASS. Returns the case ids."""
    cleared = []
    for path in sorted((folder / "run-state").glob("*.json")):
        state = home.read_json(path) or {}
        if (case_id and path.stem == case_id) or (not case_id and state.get("status") in ("FAIL", "BLOCKED", "STOPPED")):
            history.remember(folder, path.stem)
            for target in (path, folder / "results" / path.name, session.request_file(folder, path.stem)):
                target.unlink(missing_ok=True)
            live.answered(folder, path.stem)
            cleared.append(path.stem)
    return cleared


def decide(folder, analysis, case_id, accepted) -> str:
    """The user accepts or rejects a case that passed only with a changed script. Returns its status now."""
    case = next((c for c in analysis["cases"] if c["id"] == case_id), None)
    if not case:
        raise ValueError(f"{case_id} is not a case of this session")
    result = result_of(case, history.decide(folder, case_id, accepted))
    home.write_json(folder / "results" / f"{case_id}.json", result)
    Journal(folder / "journal.jsonl").add("verdict", case=case_id, accepted=accepted)
    return result["status"]


def whole_session(folder, analysis, results, left_out=()):
    """Every result the session has, in workbook order: `results` of this run, and what earlier runs stored for the cases it did not touch."""
    rows, covered = [], set(session.scope(folder, analysis)) - set(left_out)
    for case in (c for c in analysis["cases"] if c["id"] in covered):
        state = home.read_json(session.state_file(folder, case["id"])) or {}
        result = results.get(case["id"])
        if not result and state.get("status", RUNNING) != RUNNING:
            result = home.read_json(folder / "results" / f"{case['id']}.json") if state["status"] != PAUSED else None
            result = result or result_of(case, state)
        rows += [result] if result else []
    return rows


def kept(states) -> set[str]:
    """The data under the screens the AI works on: those cases go on, or are recorded, after this run."""
    return {s["data"] for s in states.values() if s.get("data") and s.get("status") == PAUSED and (s.get("paused") or {}).get("mode") != "look" and not s.get("aside")}


@contextmanager
def _ended_like_ctrl_c():
    """A closed terminal or a `kill` ends the run the way Ctrl+C does, because real records may be hidden for the case and have to come back.
    Yields a function that makes the rest deaf to them: from then on the data is being put back."""
    known = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP", "SIGBREAK") if hasattr(signal, name)] if threading.current_thread() is threading.main_thread() else []

    def stop(*_):
        raise KeyboardInterrupt
    before = {number: signal.signal(number, stop) for number in known}
    try:
        yield lambda: [signal.signal(number, signal.SIG_IGN) for number in known]
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def _left_behind(meta) -> bool:
    """An earlier run ended badly: real records may still be hidden, so also a run without data puts that right first."""
    target = workspace.env(workspace.load(meta["workspace"]), meta["env"])
    return bool(Ledger(target["url"], target["db"]).scopes())


def run(sid, folder, meta, analysis, only=None, headed=False, parallel=1, report=print, ai=None):
    """Run every approved case that has no final result yet, on up to `parallel` browsers. Returns ({case_id: result}, {case id: why it was
    left out}). A stuck case holds its browser and `ai` is asked at once. A case left out is not tested: the session is not complete until it is."""
    cases, left_out = approved(folder, analysis, only)
    if left_out:
        report(f"Not run ({len(left_out)}): " + ", ".join(left_out) + ". Their recipe changed after approval.")

    def latest(case, recipe):
        """The script as approved now. One that is being corrected and not approved yet stays as it was."""
        try:
            return approved(folder, analysis, case["id"])[0][0][1]
        except OqaError:
            return recipe
    states = {case["id"]: home.read_json(session.state_file(folder, case["id"])) or {} for case, _ in cases}
    loader = None
    if _left_behind(meta) or any((recipe or {}).get("data") and states[case["id"]].get("status", RUNNING) in (RUNNING, PAUSED) for case, recipe in cases):
        loader = Loader(meta["workspace"], meta["env"], meta["profile"], keep=kept(states))
    data = CaseData(sid, loader, report, folder)
    pool = Pool(sid, folder, meta, headed, report, latest, ai or NoAgent(), data)
    pool.load(cases)
    with _ended_like_ctrl_c() as undisturbed:
        try:
            data.begin()
            pool.run(parallel)
        finally:
            undisturbed()
            data.end(kept({case_id: home.read_json(session.state_file(folder, case_id)) or {} for case_id in states}))
    return {case["id"]: pool.results[case["id"]] for case, _ in cases if case["id"] in pool.results}, left_out
