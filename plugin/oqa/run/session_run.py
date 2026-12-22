"""Run the selected cases: one browser for the user and the AI, and more beside it for the cases that need neither."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .. import home, session
from ..browser import client
from ..errors import OqaError
from ..recipe import check, ops
from . import drive
from .engine import PASS, PAUSED, RUNNING, STOPPED, CaseRun, drive_request, new_state, result_of
from .executor import DaemonExecutor
from ..home import Journal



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
    path = session.patch_file(folder, case_id)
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


def independent(recipe) -> bool:
    """A case that may run beside others: a complete script that writes nothing, or only records named with the key of its own attempt."""
    if recipe is None or recipe.get("handoff") or recipe.get("alone"):
        return False
    return repeatable(recipe)


def repeatable(recipe) -> bool:
    """The script can start over: its records carry the key of the attempt, so a second one meets nothing the first one left."""
    writes = any(ops.may_write(c["op"], c.get("args", {})) and c["op"] not in ops.SHOWS for c in recipe["commands"])
    return not writes or ops.RUN_KEY in json.dumps(recipe["commands"])


WAIT = object()
TRIES_AGAIN = 2                                                          # a script that can start over does so by itself, when Odoo did not answer
SPARE_BROWSERS = 3                                                       # opened in place of those a paused case keeps


def needs_ai(recipe) -> bool:
    """The case is certain to stop for the AI, on its live screen."""
    return recipe is None or bool(recipe.get("handoff"))


def alone(recipe) -> bool:
    return bool(recipe and recipe.get("alone"))


def waits_elsewhere(folder, case_id, state, resume) -> bool:
    """A paused case that needs no browser now: its pictures wait for the AI, or it was set aside and nobody repaired it yet."""
    if not state or state["status"] != PAUSED:
        return False
    if (state.get("paused") or {}).get("mode") == "look":
        return True
    return bool(state.get("aside")) and not (resume and session.patch_file(folder, case_id).is_file())


class SessionRun:
    """The cases of one `oqa run` and the browsers (slots) that share them.

    The main slot, 1 at first, takes the cases in workbook order, then those that must run alone, and last those that wait for the AI. The other
    slots, without a window, take only independent cases. No case stops the others: a script that can start over never keeps its browser (it
    goes to the end of the queue when Odoo did not answer, and is set aside with its picture when it needs a repair). A case that needs its
    live screen keeps that browser, and a spare one takes its place.
    """

    def __init__(self, sid, folder, meta, cases, headed, resume, report):
        self.sid, self.folder, self.meta, self.headed, self.resume, self.report = sid, folder, meta, headed, resume, report
        self.journal, self.stop_flag, self.lock = Journal(folder / "journal.jsonl"), folder / "stop", threading.Lock()
        self.results, self.button_fixes, self.waiting, self.started, self.halted = {}, [], [], {}, False
        self.used = set()                                                # slots whose browser already ran a case
        self.working = 0                                                 # slots in the middle of a case
        self.main, self.numbers, self.spares = 1, {1}, 0
        for case, recipe in cases:
            state = home.read_json(session.state_file(folder, case["id"]))
            if state and state["status"] not in (RUNNING, PAUSED):
                self.results[case["id"]] = home.read_json(folder / "results" / f"{case['id']}.json")
            elif waits_elsewhere(folder, case["id"], state, resume):
                self.results[case["id"]] = result_of(case, state)
            else:
                self.waiting.append((case, recipe, state))
        # Only cases with an agent patch can teach a correction. Most sessions never have one.
        for path in (folder / "repair").glob("*.patch.applied.json"):
            previous = home.read_json(session.state_file(folder, path.name.removesuffix(".patch.applied.json"))) or {}
            if previous.get("status") == PASS:
                self.button_fixes.extend(previous.get("button_fixes", []))

    def slots(self, parallel):
        """The slots worth opening: those that hold a half-done case, slot 1, and as many more as there are independent cases for."""
        held = {state.get("browser", 1) for _, _, state in self.waiting if state and not state.get("aside")}
        fresh = sum((state is None or bool(state.get("aside"))) and independent(recipe) for _, recipe, state in self.waiting)
        self.numbers = held | set(range(1, min(parallel, max(fresh, 1)) + 1))
        return sorted(self.numbers)

    def take(self, slot):
        """The next case for this slot: one it left half done, else the first it may run."""
        with self.lock:
            own = next((row for row in self.waiting if row[2] and not row[2].get("aside") and row[2].get("browser", 1) == slot), None)
            row = own or next((row for row in self.waiting if (row[2] is None or row[2].get("aside")) and not alone(row[1])
                               and (independent(row[1]) or slot == self.main and not needs_ai(row[1]))), None)
            if self.halted:
                return None
            if row is None and slot == self.main and self.waiting:               # what is left may not run beside others, or waits for the AI
                free = [row for row in self.waiting if row[2] is None or row[2].get("aside")]
                row = next((row for row in free if alone(row[1])), None)
                if row and self.working:
                    return WAIT
                row = row or next(iter(free), None)
            if row is None:
                return None
            self.waiting.remove(row)
            self.working += 1
            return row

    def halt(self):
        """The slots end after their current case."""
        self.halted = True

    def work(self, slot):
        try:
            while row := self.take(slot):
                if row is WAIT:
                    time.sleep(0.2)
                    continue
                try:
                    goes_on = self.run_case(slot, *row)
                finally:
                    with self.lock:
                        self.working -= 1
                if not goes_on:
                    slot = self.spare(slot)
                    if slot is None:
                        return
        except BaseException:
            self.halt()
            raise

    def spare(self, slot):
        """The number of a new browser in place of the one a paused case keeps. None when only cases for the AI are left: it takes one at a time."""
        with self.lock:
            left = any((state is None or state.get("aside")) and not needs_ai(recipe) for _, recipe, state in self.waiting)
            if self.halted or not left or self.spares >= SPARE_BROWSERS:
                return None
            self.spares += 1
            number = max(self.numbers) + 1
            self.numbers.add(number)
            if slot == self.main:
                self.main = number
            return number

    def executor(self, slot):
        """(executor, True when its browser was opened by this run). A browser that closed since the last case is opened again, so losing it
        costs one case and not all that follow."""
        name = session.browser_name(self.sid, slot)
        if slot in self.started and not client.alive(client.meta(name)):
            self.reopen(slot)
        if slot not in self.started:
            fresh = not client.alive(client.meta(name))
            client.start(name, self.meta["workspace"], self.meta["env"], self.meta["profile"], self.headed and slot in (1, self.main))
            self.started[slot] = DaemonExecutor(name, self.folder), fresh
        return self.started[slot]

    def reopen(self, slot):
        self.report(f"browser {slot} was closed: opening a new one")
        self.journal.add("browser-lost", browser=slot)
        del self.started[slot]
        self.used.discard(slot)

    def ready(self, slot, new_case):
        """The executor for a case. A new case starts on the first account and tab of a browser that was used before."""
        executor, fresh = self.executor(slot)
        if new_case and (slot in self.used or not fresh):
            try:
                executor.reset()
            except (OqaError, OSError):                                  # the window is gone although its process still answered
                self.reopen(slot)
                executor, fresh = self.executor(slot)
        self.used.add(slot)
        return executor, fresh

    def store(self, case, state, result):
        home.write_json(session.state_file(self.folder, case["id"]), state)
        home.write_json(self.folder / "results" / f"{case['id']}.json", result)
        self.results[case["id"]] = result

    def run_case(self, slot, case, recipe, state) -> bool:
        """Run or continue one case. False when this slot can take no other case."""
        executor, fresh = self.ready(slot, state is None)
        executor.case = case["id"]
        half_done, state = state is not None, state or new_state(slot)
        if (state.get("paused") or {}).get("mode") == "drive":
            self.results[case["id"]] = result_of(case, state)
            return False
        if recipe is None:
            return self.hand_over(case, state, executor)
        path = session.state_file(self.folder, case["id"])
        run_case = CaseRun(case, recipe, executor, self.journal, state, lambda: home.write_json(path, state), self.stop_flag.exists,
                           button_fixes=self.button_fixes)
        if state["status"] == PAUSED and not self.repaired(case, run_case):
            self.results[case["id"]] = run_case.result()
            return False
        lost = run_case.interrupted() if half_done else None
        if state.pop("aside", False):                                # its browser went on: a new attempt, with the repair
            self.start_over(case, state, slot, "it was set aside")
            lost = None
        elif lost and repeatable(recipe):                            # its own records have new names, so nothing is made twice
            self.start_over(case, state, slot, f"the run ended during {lost['id']}")
            lost = None
        elif fresh and state["cursor"] and not lost:                 # a new browser has none of the screens a half-done case left open
            self.start_over(case, state, slot, "the browser was closed")
        run_case.save()
        self.report(f"case {case['id']}: running")
        result = run_case.hold(lost) if lost else run_case.run()
        unknown = bool((result.get("paused") or {}).get("unknown")) and repeatable(recipe)
        paused = result.get("paused") or {}
        if not paused or paused.get("mode") == "look" or unknown or not paused.get("mode") and repeatable(recipe):      # its browser goes on
            run_case.clean_up()
        if unknown and state.get("again", 0) < TRIES_AGAIN:
            return self.try_again(case, recipe, state, run_case)
        if unknown:                                                  # three attempts: the agent looks at the picture, not at the live screen
            del state["paused"]["mode"]
        if result["status"] == PASS:
            self.button_fixes.extend(state.get("button_fixes", []))
        self.store(case, state, result)
        self.report(f"case {case['id']}: {result['status']}" + (f" ({result['reason']})" if result["reason"] and result["status"] != PASS else ""))
        if result["status"] != PAUSED:
            return True
        paused = result["paused"]
        if paused.get("mode") == "look":
            return True
        aside = not paused.get("mode") and repeatable(recipe)
        if aside:
            state["aside"] = True
            paused.update(aside=True, browser="")
            run_case.save()
        home.write_json(session.request_file(self.folder, case["id"]), paused)
        return aside

    def try_again(self, case, recipe, state, run_case):
        """Back to the end of the queue: Odoo did not answer in time, and a new attempt meets nothing this one left."""
        self.report(f"case {case['id']}: starts over later ({state['reason'].splitlines()[0]})")
        state.update(status=RUNNING, reason="", paused=None, aside=True, again=state.get("again", 0) + 1)
        run_case.save()
        with self.lock:
            self.waiting.append((case, recipe, state))
        return True

    def start_over(self, case, state, slot, reason):
        """A new attempt from the first command. What the agent repaired stays."""
        self.journal.add("restart", case=case["id"], reason=reason, cursor=state["cursor"])
        again = new_state(slot)
        if state["run_key"].startswith(again["run_key"]):            # within the same second: its records need names and numbers of their own
            again.update(run_key=state["run_key"] + "9", num=max(again["num"], state.get("num", 0) + 100))
        state.update({**again, "patches": state["patches"], "repairs": state["repairs"], "again": state.get("again", 0)})

    def hand_over(self, case, state, executor) -> bool:
        """A case without a script waits for the AI, on the browser as it is."""
        if self.stop_flag.exists():
            state.update(status=STOPPED, reason="stopped by the user")
            self.store(case, state, result_of(case, state))
            return False
        request = drive_request(case, executor)
        state, result = drive.waiting(case, request)
        home.write_json(session.state_file(self.folder, case["id"]), state)
        home.write_json(session.request_file(self.folder, case["id"]), request)
        self.journal.add("paused", case=case["id"], command="drive", mode="drive")
        self.report(f"case {case['id']}: no script, waiting for the AI to drive it")
        self.results[case["id"]] = result
        return False

    def repaired(self, case, run_case) -> bool:
        """Apply the repair the agent wrote. False when there is none or it is not allowed."""
        patch = take_patch(self.folder, case["id"]) if self.resume else None
        if patch is None:
            return False
        try:
            run_case.resume(patch)
        except ValueError as error:
            self.journal.add("patch-rejected", case=case["id"], reason=str(error))
            home.write_json(self.folder / "repair" / f"{case['id']}.rejected.json", {"reason": str(error)})
            return False
        return True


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


def run(sid, folder, meta, analysis, only=None, headed=False, resume=False, parallel=1, report=print):
    """Run every approved case that has no final result yet, on up to `parallel` browsers. Returns ({case_id: result}, {case id: why it was
    left out}). A paused case holds its browser. A case left out is not tested: the session is not complete until it is."""
    cases, left_out = approved(folder, analysis, only)
    if left_out:
        report(f"Not run ({len(left_out)}): " + ", ".join(left_out) + ". Their recipe changed after approval.")
    job = SessionRun(sid, folder, meta, cases, headed, resume, report)
    slots = job.slots(parallel) if job.waiting else []
    if len(slots) < 2:
        for slot in slots:
            job.work(slot)
    else:
        with ThreadPoolExecutor(len(slots)) as pool:
            workers = [pool.submit(job.work, slot) for slot in slots]
            try:
                for worker in workers:
                    worker.result()
            finally:
                job.halt()
    return {case["id"]: job.results[case["id"]] for case, _ in cases if case["id"] in job.results}, left_out
