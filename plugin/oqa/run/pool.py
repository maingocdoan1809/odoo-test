"""The browsers of one `oqa run` and the cases that share them.

A case that gets stuck keeps its browser as it is and the AI is asked at once, while the other cases go on in other browsers. The run looks for
the answer all the time: a repaired case goes on from the very command it stopped at, on the same screen. Nobody has to start the run again.
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .. import home, session
from ..browser import client
from ..errors import OqaError
from ..home import Journal
from ..recipe import scope
from ..recipe.scope import repeatable
from . import drive, live, repair
from .case_data import CaseData
from .engine import BLOCKED, FAIL, PASS, PAUSED, RUNNING, STOPPED, CaseRun, drive_request, new_state, resolve, result_of, tag
from .executor import DaemonExecutor

HELD_BROWSERS = 5                    # stuck cases that keep their screen at the same time
TRIES_AGAIN = 2                      # a script that can start over does so by itself, when Odoo did not answer
TICK = 0.1
LISTEN_EVERY = 1
BEAT_EVERY = 2
AWAKE_EVERY = 60                     # a browser nobody talks to closes by itself after two hours


def independent(recipe) -> bool:
    """A case that may run beside others: a complete script that writes nothing, or only records named with the key of its own attempt."""
    return not needs_ai(recipe) and not alone(recipe) and not scope.whole(recipe) and repeatable(recipe)


def needs_ai(recipe) -> bool:
    """The case is certain to stop for the AI, on its live screen."""
    return recipe is None or bool(recipe.get("handoff"))


def alone(recipe) -> bool:
    return bool(recipe and recipe.get("alone"))


def shares(recipe) -> bool:
    """It may run beside cases that need the same data: none of them changes anything."""
    return scope.whole(recipe) and not alone(recipe) and scope.shares(recipe)


def take_patch(folder, case_id):
    """The repair the agent wrote for the paused case, or None. The file is renamed once read."""
    path = session.patch_file(folder, case_id)
    patch = home.read_json(path)
    if patch is not None:
        path.replace(path.with_suffix(".applied.json"))
    return patch


class NoAgent:
    """Nobody to ask: a stuck case waits until the run is started again."""
    wait = False

    def listening(self):
        return False

    def working_on(self, case_id):
        return False

    def ask(self, paused):
        pass

    def review(self, case_id):
        pass

    def reviewing(self):
        return []


@dataclass
class Held:
    """A case that waits for the AI. `slot` is the browser it keeps, None when it gave it back."""
    case: dict
    recipe: dict | None
    paused: dict
    slot: int | None
    asked: bool = False
    fixes: int = 0                   # how many corrections of other cases were already tried on it

    @property
    def driven(self):
        return self.paused.get("mode") == "drive"


class Pool:
    """Workers take cases from one list. The main worker, whose window the user sees, takes them in workbook order, then those that must run
    alone, then those whose screen counts everything in the database, one set of data after the other, and last those that are certain to need
    the AI, one at a time. The other workers take only independent cases, and cases that look at the same data without changing it."""

    def __init__(self, sid, folder, meta, headed, report, latest, ai, data=None):
        self.sid, self.folder, self.meta, self.headed, self.report, self.latest, self.ai = sid, folder, meta, headed, report, latest, ai
        self.journal, self.stop_flag, self.lock = Journal(folder / "journal.jsonl"), folder / "stop", threading.Lock()
        self.results, self.button_fixes = {}, []
        self.data = data or CaseData(sid, None, report, folder)
        self.waiting = []                                                # rows (case, recipe, state) a worker may take
        self.running = {}                                                # case id -> recipe
        self.held = {}                                                   # case id -> Held
        self.booked = set()                                              # cases about to be held
        self.stuck = {}                                                  # case id -> the button it stopped at, in the order they stopped
        self.taken = set()                                               # numbers of the browsers that hold a case or belong to a worker
        self.started, self.used = {}, set()                              # browsers this run talked to, and those that already ran a case
        self.halted = self.interrupted = self.expecting = self.lane = False
        self.due = {}
        self.cases, self.urgent = {}, set()                              # every case of the run; those that run again before the rest

    def load(self, cases):
        for case, recipe in cases:
            self.cases[case["id"]] = case, recipe
            live.answered(self.folder, case["id"])                       # asked of a run that ended before it could answer
            state = home.read_json(session.state_file(self.folder, case["id"]))
            if state and state["status"] == PAUSED:
                self.results[case["id"]] = result_of(case, state)
                if (state["paused"] or {}).get("mode") != "look":        # its pictures wait for the AI, nothing is left to run
                    self.keep(case, recipe, state, None if state.get("aside") else state.get("browser", 1))
            elif state and state["status"] != RUNNING:
                self.results[case["id"]] = home.read_json(self.folder / "results" / f"{case['id']}.json")
            else:
                self.waiting.append((case, recipe, state))
                if state and not state.get("aside"):
                    self.taken.add(state.get("browser", 1))
        # Only cases with an agent patch can teach a correction. Most sessions never have one.
        for path in (self.folder / "repair").glob("*.patch.applied.json"):
            previous = home.read_json(session.state_file(self.folder, path.name.removesuffix(".patch.applied.json"))) or {}
            if previous.get("status") == PASS:
                self.button_fixes.extend(previous.get("button_fixes", []))

    # Which case is next

    def rank(self, row, main, lane=False):
        """When this worker may take the case: the lowest first. None: not now. A case that runs again goes before all others: in the side
        lane when it may run beside the rest, else the others make room for it."""
        case, recipe, state = row
        urgent = case["id"] in self.urgent
        beside = urgent and self.lane and (independent(recipe) or shares(recipe))
        if lane != beside and (lane or beside):
            return None
        if not urgent and self.running and any(c["id"] in self.urgent and not independent(r) for c, r, _ in self.waiting):
            return None
        screens = [h for h in self.held.values() if h.slot]
        group = self.data.group(case["id"], recipe)
        if not main and not independent(recipe) and not shares(recipe) or any(alone(r) for r in self.running.values()):
            return None
        if not self.fits(group, recipe, screens):
            return None
        if self.expecting and any(alone(h.recipe) for h in screens):       # what it changed for everybody is not put back yet
            return None
        if alone(recipe):
            return None if self.running or self.expecting and screens else 0 if urgent else 2
        if urgent or state and not state.get("aside"):                   # runs again; half done, or repaired: its screen is waiting
            return 0
        later = 0 if not group else 1 if self.data.is_current(case["id"], recipe) else 2          # the data that is already there goes first
        if needs_ai(recipe):
            busy = any(needs_ai(h.recipe) for h in screens) or any(alone(r) or scope.whole(r) and not needs_ai(r) for _, r, _ in self.waiting)
            return None if busy else 5 + later
        if group:
            return 2 + later
        return None if not repeatable(recipe) and len(screens) >= HELD_BROWSERS else 1

    def fits(self, group, recipe, screens) -> bool:
        """Nothing that runs, and no screen the AI works on, needs other data than this case, or could change what it counts."""
        at_work = [(self.data.group(case_id, r), r) for case_id, r in self.running.items()]
        if not group:
            return not any(other for other, _ in at_work)
        beside = shares(recipe) and all(other == group and shares(r) for other, r in at_work)
        kept = [self.data.group(h.case["id"], h.recipe) for h in screens]
        return (not at_work or beside) and all(other is None or other == group and shares(recipe) for other in kept)

    def take(self, main, lane=False):
        with self.lock:
            ranked = [(rank, i) for i, row in enumerate(self.waiting) if (rank := self.rank(row, main, lane)) is not None]
            if self.halted or not ranked:
                return None
            row = self.waiting.pop(min(ranked)[1])
            self.running[row[0]["id"]] = row[1]
            return row

    def over(self) -> bool:
        """Nothing runs, nothing can start, and no answer of the AI is to be expected: no stuck case, none it still looks over."""
        with self.lock:
            if self.running or any(self.rank(row, True) is not None or self.rank(row, False, True) is not None for row in self.waiting):
                return False
            if live.asked(self.folder) and not self.stop_flag.exists():
                return False
            return self.stop_flag.exists() or not self.expecting or not self.held and not self.ai.reviewing()

    # Workers

    def run(self, parallel):
        rows = [(recipe, state) for _, recipe, state in self.waiting] + [(h.recipe, None) for h in self.held.values()]
        if not rows:
            return
        for held in [h for h in self.held.values() if h.driven and h.slot]:          # the AI needs a screen, also after a restart of the computer
            self.executor(held.slot, True)
        self.poll()                                                      # what was repaired before this run goes first
        count = min(parallel, max(1, sum(independent(recipe) or shares(recipe) for recipe, _ in rows)))
        self.lane = self.ai.wait                                         # a run that waits for the AI can be asked to run a case again
        with ThreadPoolExecutor(count + self.lane) as threads:
            workers = [threads.submit(self.work, number == 0) for number in range(count)]
            workers += [threads.submit(self.work, False, True)] if self.lane else []
            try:
                self.watch(workers)
            except KeyboardInterrupt:
                self.interrupted = True
                raise
            finally:
                self.halted = True
                session.unmark_running(self.folder)
            for worker in workers:
                worker.result()

    def watch(self, workers):
        """Until the run is over: collect what the AI answered and ask it about what got stuck."""
        while not any(worker.done() for worker in workers):
            if self.every("beat", BEAT_EVERY):
                session.mark_running(self.folder)
            self.poll()
            if self.over():
                # An answer given from here on starts the run again. One given just before is still seen by this last look.
                session.unmark_running(self.folder)
                self.poll()
                if self.over():
                    return
                self.due.pop("beat")
            time.sleep(TICK)

    def every(self, what, seconds):
        now = time.monotonic()
        if now < self.due.get(what, 0):
            return False
        self.due[what] = now + seconds
        return True

    def work(self, main, lane=False):
        slot = None                                                      # the browser this worker goes on with
        try:
            while not self.halted:
                row = self.take(main, lane)
                if row is None:
                    time.sleep(TICK / 2)
                    continue
                state = row[2]
                kept = False
                try:
                    half_done = state is not None and not state.get("aside")
                    use = state.get("browser", 1) if half_done else slot or self.number(main)
                    slot = slot or use
                    kept = self.run_case(use, main, *row)
                    if not kept:
                        self.data.done(home.read_json(session.state_file(self.folder, row[0]["id"])) or {})
                finally:
                    with self.lock:
                        del self.running[row[0]["id"]]
                        self.urgent.discard(row[0]["id"])
                if kept:
                    slot = None if use == slot else slot
                elif use != slot:
                    self.give_back(use)
        except BaseException:
            self.halted = True
            raise

    def number(self, main) -> int:
        """A browser nobody uses. The first one is the window of the main worker."""
        with self.lock:
            number = 1 if main else 2
            while number in self.taken:
                number += 1
            self.taken.add(number)
            return number

    def give_back(self, slot):
        with self.lock:
            self.taken.discard(slot)

    def executor(self, slot, main):
        """(executor, True when its browser was opened by this run). A browser that closed since the last case is opened again, so losing it
        costs one case and not all that follow."""
        name = session.browser_name(self.sid, slot)
        if slot in self.started and not client.alive(client.meta(name)):
            self.reopen(slot, "it does not answer")
        if slot not in self.started:
            fresh = not client.alive(client.meta(name))
            client.start(name, self.meta["workspace"], self.meta["env"], self.meta["profile"], self.headed and main)
            self.started[slot] = DaemonExecutor(name, self.folder), fresh
            return self.started[slot]
        return self.started[slot][0], False

    def reopen(self, slot, why):
        self.report(f"browser {slot} was closed: opening a new one")
        self.journal.add("browser-lost", browser=slot, reason=why)
        del self.started[slot]
        self.used.discard(slot)

    def ready(self, slot, begins, main):
        """The executor for a case. A case that begins does so on the first account and tab of a browser that was used before."""
        executor, fresh = self.executor(slot, main)
        if begins and (slot in self.used or not fresh):
            try:
                executor.reset()
            except (OqaError, OSError) as error:                         # the window is gone although its process still answered
                self.reopen(slot, str(error))
                executor, fresh = self.executor(slot, main)
        self.used.add(slot)
        return executor, fresh

    def stopped(self):
        if self.interrupted:                                             # Ctrl+C: the state stays as it is, the next run goes on from it
            raise KeyboardInterrupt
        return self.stop_flag.exists()

    # One case

    def run_case(self, slot, main, case, recipe, state) -> bool:
        """Run or continue one case. True when it keeps this browser for the AI."""
        if state is None and self.stopped():                             # nothing is opened or loaded for a case that will not run
            state = {**new_state(slot), "status": STOPPED, "reason": "stopped by the user"}
            self.store(case, state, result_of(case, state))
            return False
        executor, fresh = self.ready(slot, state is None or bool(state.get("aside")), main)
        executor.case = case["id"]
        half_done, state = state is not None, state or new_state(slot)
        if recipe and not half_done:
            state.update(live.history(self.folder, case["id"]))          # what the attempts before this one found and promised
            state.setdefault("promised", live.promise(recipe))
        state["tag"] = tag(self.sid, case["id"])
        if recipe is None:
            return self.hand_over(slot, case, state, executor)
        path = session.state_file(self.folder, case["id"])
        attempt = CaseRun(case, recipe, executor, self.journal, state, lambda: home.write_json(path, state), self.stopped, button_fixes=self.button_fixes)
        restart = False
        if state["status"] == PAUSED:
            patch = take_patch(self.folder, case["id"])
            try:
                attempt.resume(patch)
            except ValueError as error:
                self.journal.add("patch-rejected", case=case["id"], reason=str(error))
                home.write_json(self.folder / "repair" / f"{case['id']}.rejected.json", {"reason": str(error)})
                self.keep(case, recipe, state, None if state.get("aside") else slot)
                return not state.get("aside")
            restart = repair.is_restart(patch) and repeatable(recipe)
        lost, why = attempt.interrupted() if half_done else None, "the run ended while this command was being carried out"
        if state.pop("aside", False):                                    # its browser went on: a new attempt, with the repair
            self.start_over(case, state, slot, "it was set aside")
            lost = None
        elif restart:
            executor.reset()
            self.start_over(case, state, slot, "the agent asked for it")
        elif lost and repeatable(recipe):                                # its own records have new names, so nothing is made twice
            self.start_over(case, state, slot, f"the run ended during {lost['id']}")
            lost = None
        elif fresh and state["cursor"] and not lost:                     # a new browser has none of the screens a half-done case left open
            if repeatable(recipe) or not repair.wrote(state):
                self.start_over(case, state, slot, "the browser was closed")
            else:
                lost, why = attempt.command(min(state["cursor"], len(recipe["commands"]) - 1)), "the browser was closed after the case had changed data"
        if why_not := self.data.load(case["id"], recipe, state, lambda value: resolve(value, state)):
            return self.without_data(case, state, attempt, why_not)
        attempt.save()
        self.report(f"case {case['id']}: running")
        return self.settle(slot, case, recipe, state, attempt, attempt.hold(lost, why) if lost else attempt.run())

    def without_data(self, case, state, attempt, reason) -> bool:
        """Never test a case on data that is not its own: what the screen shows would be taken for a fault of Odoo."""
        state["failures"] = []                                           # seen on data that was not the case's own
        self.store(case, state, attempt.finish(BLOCKED, reason))
        self.report(f"case {case['id']}: {BLOCKED} ({reason})")
        return False

    def settle(self, slot, case, recipe, state, attempt, result) -> bool:
        """Store what came out. True when the case keeps its browser for the AI."""
        paused = (result["paused"] or {}) if result["status"] == PAUSED else {}
        looks = paused.get("mode") == "look"
        unknown = bool(paused.get("unknown")) and repeatable(recipe)
        # A script with a cleanup changed something other cases need: it is put back now, not after the AI had its turn. The same goes for the
        # data of a screen that counts everything: the next case needs its own there.
        gives_way = bool(recipe.get("cleanup")) or scope.whole(recipe)
        aside = unknown or bool(paused) and not paused.get("mode") and repeatable(recipe) and (gives_way or not self.keeps_screen(case["id"]))
        if (looks or result["status"] in (PASS, FAIL)) and (why := self.data.recheck(case["id"], recipe, state)):
            state["paused"], paused, looks = None, {}, False
            state["failures"] = []
            result = attempt.finish(BLOCKED, why)
        if not paused or looks or aside:                                 # its browser goes on
            attempt.clean_up()
        if unknown and state.get("again", 0) < TRIES_AGAIN:
            return self.try_again(case, recipe, state, attempt)
        if unknown:                                                      # three attempts: the agent looks at the picture, not at the live screen
            del paused["mode"]
        if aside:
            state["aside"] = True
            paused.update(aside=True, browser="")
        if paused and not looks:
            paused["repeatable"] = repeatable(recipe)
        if result["status"] == PASS:
            self.button_fixes.extend(state.get("button_fixes", []))
        self.store(case, state, result)
        self.report(f"case {case['id']}: {result['status']}" + (f" ({result['reason']})" if result["reason"] and result["status"] != PASS else ""))
        self.look_over(case["id"], result)
        if not paused or looks:
            return False
        self.keep(case, recipe, state, None if aside else slot)
        return not aside

    def store(self, case, state, result):
        home.write_json(session.state_file(self.folder, case["id"]), state)
        home.write_json(self.folder / "results" / f"{case['id']}.json", result)
        self.results[case["id"]] = result
        if result["status"] != PAUSED:
            self.stuck.pop(case["id"], None)

    def look_over(self, case_id, result):
        """A script runs for the first time in a real run, so it may be what is wrong: the AI looks at a case that did not pass at once."""
        if result["status"] in (FAIL, BLOCKED) and self.expecting:
            self.ai.review(case_id)

    def keeps_screen(self, case_id) -> bool:
        """A place among the held browsers for this case, or False. It is booked at once: two cases can get stuck at the same moment."""
        with self.lock:
            if sum(1 for h in self.held.values() if h.slot) + len(self.booked) >= HELD_BROWSERS:
                return False
            self.booked.add(case_id)
            return True

    def try_again(self, case, recipe, state, attempt) -> bool:
        """Back to the end of the queue: Odoo did not answer in time, and a new attempt meets nothing this one left."""
        self.report(f"case {case['id']}: starts over later ({state['reason'].splitlines()[0]})")
        state.update(status=RUNNING, reason="", paused=None, aside=True, again=state.get("again", 0) + 1)
        attempt.save()
        with self.lock:
            self.waiting.append((case, recipe, state))
        return False

    def start_over(self, case, state, slot, reason):
        """A new attempt from the first command. What the agent repaired stays."""
        self.journal.add("restart", case=case["id"], reason=reason, cursor=state["cursor"])
        again = new_state(slot)
        if state["run_key"].startswith(again["run_key"]):                # within the same second: its records need names and numbers of their own
            again.update(run_key=state["run_key"] + "9", num=max(again["num"], state.get("num", 0) + 100))
        state.update({**again, "patches": state["patches"], "repairs": state["repairs"], "again": state.get("again", 0)})

    def hand_over(self, slot, case, state, executor) -> bool:
        """A case without a script waits for the AI, on the browser as it is."""
        if self.stopped():
            state.update(status=STOPPED, reason="stopped by the user")
            self.store(case, state, result_of(case, state))
            return False
        state, result = drive.waiting(case, drive_request(case, executor))
        state["browser"] = slot
        self.journal.add("paused", case=case["id"], command="drive", mode="drive")
        self.report(f"case {case['id']}: no script, waiting for the AI to drive it")
        self.store(case, state, result)
        self.keep(case, None, state, slot)
        return True

    # The AI

    def keep(self, case, recipe, state, slot):
        """The case waits for the AI from now on."""
        paused = state["paused"] or {}
        home.write_json(session.request_file(self.folder, case["id"]), paused)
        key = repair.button_name(paused)
        with self.lock:
            self.booked.discard(case["id"])
            if self.stuck.get(case["id"]) != key:
                self.stuck.pop(case["id"], None)
            if key:
                self.stuck[case["id"]] = key
            self.held[case["id"]] = Held(case, recipe, paused, slot, fixes=0)
            if slot:
                self.taken.add(slot)

    def run_again(self, case_id):
        """The AI corrected the script of a case that did not pass: it goes to the front, with the script approved now."""
        with self.lock:
            if case_id in self.running:                                  # not finished with it yet: looked at again in a moment
                return
        try:
            if case_id in self.held:
                raise ValueError("it still waits for the AI")
            if case_id not in self.cases:
                raise ValueError("it is not a case of this run")
            case, known = self.cases[case_id]
            recipe = self.latest(case, known)
            if recipe != home.read_json(self.folder / "recipes" / f"{case_id}.json"):
                raise ValueError("its corrected script is not approved")
            state = home.read_json(session.state_file(self.folder, case_id)) or {}
            if why := live.refusal(state, recipe):
                raise ValueError(why)
        except (ValueError, OqaError) as error:
            live.answered(self.folder, case_id)
            self.journal.add("rerun-refused", case=case_id, reason=str(error))
            self.report(f"case {case_id}: not run again ({error})")
            return
        with self.lock:
            live.accept(self.folder, case_id, state, recipe)
            self.results.pop(case_id, None)
            self.cases[case_id] = case, recipe
            self.urgent.add(case_id)
            self.waiting.append((case, recipe, None))
        self.journal.add("rerun-live", case=case_id)
        self.report(f"case {case_id}: runs again with its corrected script")

    def poll(self):
        for case_id in live.asked(self.folder):
            self.run_again(case_id)
        if self.every("listen", LISTEN_EVERY):
            listening = self.ai.listening()
            self.expecting = listening and self.ai.wait
            for case_id in list(self.held) if listening else []:
                self.ask(case_id)
        awake = self.every("awake", AWAKE_EVERY)
        for case_id, held in list(self.held.items()):
            if awake and held.slot:
                client.alive(client.meta(session.browser_name(self.sid, held.slot)))
            state = home.read_json(session.state_file(self.folder, case_id))
            if not state:
                continue
            if state["status"] != PAUSED or (state["paused"] or {}).get("mode") == "look":          # the AI recorded it, or gave up
                self.release(held, state)
            elif not held.driven and (self.repaired(case_id) or self.same_fix(held, state)):
                self.bring_back(held, state)

    def repaired(self, case_id) -> bool:
        """The repair is there and the AI is done with it: `oqa dashboard done` checks it first, and tells the AI what is wrong."""
        return session.patch_file(self.folder, case_id).is_file() and not self.ai.working_on(case_id)

    def ask(self, case_id):
        """Ask the AI, once. A case that stopped at the same button as an earlier one waits for it: the correction may fit both."""
        held, key = self.held[case_id], self.stuck.get(case_id)
        if held.asked or key and next(c for c, other in list(self.stuck.items()) if other == key) != case_id:
            return
        if not held.driven and held.fixes != len(self.button_fixes):     # a correction that just passed is tried first
            return
        self.ai.ask(held.paused)
        held.asked = True
        self.report(f"case {case_id}: the AI is asked")

    def same_fix(self, held, state) -> bool:
        """A correction that passed in another case fits this one, on the screen it holds."""
        fixes = list(self.button_fixes)
        if held.asked or held.fixes == len(fixes):
            return False
        held.fixes = len(fixes)
        command = {"id": held.paused["command"], "op": held.paused.get("op"), "args": held.paused.get("args", {})}
        if not held.slot:                                                # no screen to look at: the new attempt finds out
            return any(repair.same_button(command, fix) for fix in fixes)
        return bool(repair.reusable_button(DaemonExecutor(session.browser_name(self.sid, held.slot), self.folder), command, fixes))

    def bring_back(self, held, state):
        """Its next worker applies the repair. Scripts the AI corrected on the way are read again."""
        restart = repair.is_restart(home.read_json(session.patch_file(self.folder, held.case["id"])))
        recipe = self.latest(held.case, held.recipe) if restart else held.recipe
        with self.lock:
            self.waiting = [(case, self.latest(case, script) if known is None else script, known) for case, script, known in self.waiting]
            del self.held[held.case["id"]]
            self.waiting.append((held.case, recipe, state))

    def release(self, held, state):
        if state["status"] in (PASS, FAIL) and (why := self.data.recheck(held.case["id"], held.recipe, state)):
            state.update(status=BLOCKED, reason=why, failures=[])
            home.write_json(session.state_file(self.folder, held.case["id"]), state)
            home.write_json(self.folder / "results" / f"{held.case['id']}.json", result_of(held.case, state))
        result = result_of(held.case, state)
        self.results[held.case["id"]] = result
        self.report(f"case {held.case['id']}: {result['status']} (from the AI)")
        if not held.driven:                                              # one the AI drove, it has already seen
            self.look_over(held.case["id"], result)
        with self.lock:
            del self.held[held.case["id"]]
            self.stuck.pop(held.case["id"], None)
            self.taken.discard(held.slot)
        self.data.done(state)
