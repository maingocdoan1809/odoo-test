"""Run the commands of one approved recipe through an executor, keeping the journal and a state that survives a pause.

Executor contract: `perform(command) -> {"status", "actual", "value", "message"}` where status is
  ok        the command did what it should
  mismatch  an assertion saw something else (`actual` holds what the screen shows)
  refused   Odoo refused the action with an error dialog (`message` holds its text)
  locator   a control could not be found before anything was done: safe to retry or repair
  unknown   something went wrong after the action started: the effect is not known
  blocked   the screen cannot be tested (missing setting, bad command): nothing to repair
`snapshot(name)` saves a picture and returns its path; `controls()` lists what is visible.
`name` is its browser, for the agent that takes over. `button_context(op, before, after)` identifies an unambiguous replacement on the current screen.

The state (cursor, outputs, steps, patches) is saved after every command. A paused case resumes from it in a new process.
"""
import time

from ..recipe import ops
from . import history, repair
from ..home import STAMP, Journal

RUNNING, PAUSED, PASS, FAIL, BLOCKED, STOPPED = "RUNNING", "PAUSED", "PASS", "FAIL", "BLOCKED", "STOPPED"
REPEATABLE = {"open", "menu", "reload"}                      # only show a screen: a slow Odoo gets a second chance


FILLS = {"set", "line.set", "label.fill", "label.choose"}     # type into a field: the screen stays the same
LOOK = "LOOK"                                                 # step status: the picture is taken, the AI has not judged it yet


def attempt_number(slot):
    """A number no other attempt uses, with room for a few neighbours ({num-2} .. {num+7}), far below the 2,000,000,000 an integer field holds."""
    return int(time.time()) % 10_000_000 * 100 + slot % 10 * 10


def new_state(slot=1):
    """`slot` is the browser of the case. It is part of the run key, so two cases that start in the same second do not share names."""
    return {"status": RUNNING, "reason": "", "browser": slot, "run_key": time.strftime("%m%d%H%M%S") + str(slot), "num": attempt_number(slot), "cursor": 0, "outputs": {}, "steps": {}, "patches": {},
            "repairs": {}, "failures": [], "writes_locked": False, "paused": None, "clicked": {}, "closed": None}


def tag(sid, case_id) -> str:
    """Short enough for a name, and still leads to the session and the case."""
    return f"{sid[-4:]}-{case_id}"


def verdict(state, status, reason):
    """The status and reason of a case that went on after failed checks: whatever happened later, it did not pass."""
    failures = state.get("failures") or []
    if not failures or status not in (PASS, FAIL, BLOCKED):
        return status, reason
    said = f"{len(failures)} check(s) failed: " + "; ".join(f"step {f['step']}: {f['message']}" for f in failures)
    if reason and not reason.startswith(said):
        said += f". Then: {reason}"
    elif reason:
        said = reason
    return FAIL if status == FAIL or any(f["status"] == FAIL for f in failures) else BLOCKED, said


def result_of(case, state):
    steps = [state["steps"][k] for k in sorted(state["steps"], key=int)]
    failed = {}
    for failure in state.get("failures") or []:
        if failed.get(failure["step"]) != FAIL:
            failed[failure["step"]] = failure["status"]
    steps = [{**step, "status": failed[step["n"]]} if step["n"] in failed else step for step in steps]
    status, reason = verdict(state, state["status"], state["reason"])
    if history.waits({**state, "status": status}):                       # passed, with another script than the one that failed
        status = history.NEEDS_USER
    return {"id": case["id"], "title": case["title"], "status": status, "reason": reason, "steps": steps, **({"first": state["first"]} if state.get("first") else {}),
            "ai_judged": [s["n"] for s in steps if s.get("judged_by") == "ai"], "paused": state.get("paused")}


def drive_request(case, executor, why="no approved script: the AI drives this case"):
    """Keep the live screen and the frozen testcase together for the agent."""
    return {"case": case["id"], "command": "drive", "mode": "drive", "browser": executor.name, "error": why, "testcase": case, "since": time.strftime(STAMP),
            "controls": executor.controls(), "screenshot": executor.snapshot(f"{case['id']}/drive-start")}


def resolve(value, state):
    """The arguments a command really runs with: {"ref": id} is a value read earlier, {run} the key of this attempt, {num} its number,
    {tag} the session and the case."""
    if isinstance(value, dict):
        return state["outputs"][value["ref"]] if set(value) == {"ref"} else {k: resolve(v, state) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, state) for v in value]
    if not isinstance(value, str):
        return value
    return ops.NUM_KEY.sub(lambda found: str(state.get("num", 0) + int(found[1] or 0)), value.replace(ops.RUN_KEY, state.get("run_key", "")).replace(ops.TAG_KEY, state.get("tag", "")))


class CaseRun:
    def __init__(self, case, recipe, executor, journal: Journal, state, save, stopped=lambda: False, *, button_fixes=()):
        self.case, self.recipe, self.executor, self.journal = case, recipe, executor, journal
        self.state, self.save, self.stopped = state, save, stopped
        self.commands = recipe["commands"]
        self.button_fixes = button_fixes
        self.checks = {e["check"]: e["step"] for e in recipe["expected"]}
        self.analysis_steps = {s["n"]: s for s in case["steps"]}

    def step(self, n):
        return self.state["steps"].setdefault(str(n), {
            "n": n, "action": self.analysis_steps[n]["action"], "expected": self.analysis_steps[n]["expected"],
            "actual": None, "status": "NOT_RUN", "shots": [], "commands": []})

    def command(self, index):
        base = self.commands[index]
        args = self.state["patches"].get(base["id"], base.get("args", {}))
        return {**base, "args": args}

    def resume(self, patch):
        """Apply the repair the agent wrote for the paused command. Raises ValueError when it is not allowed. None: the correction of another
        case fits, and `run` applies it."""
        paused = self.state["paused"]
        if not paused:
            raise ValueError("this case is not waiting for a repair")
        if patch is None:
            self.state.update(paused=None, status=RUNNING)
            return self.save()
        if repair.retries(patch):
            self.journal.add("retry", case=self.case["id"], command=paused["command"])
            self.state["repairs"][paused["command"]] = self.state["repairs"].get(paused["command"], 0) + 1
            self.state.update(paused=None, status=RUNNING)
            return self.save()
        if repair.restarts(self.state, patch):                # the script itself may have been corrected and approved meanwhile
            stuck = paused["command"]
            self.journal.add("restart", case=self.case["id"], reason="the agent prepared the data or corrected the script", command=stuck)
            self.state["repairs"][stuck] = self.state["repairs"].get(stuck, 0) + 1
            self.state.update(paused=None, status=RUNNING, cursor=0, steps={}, outputs={}, failures=[], clicked={}, closed=None)
            return self.save()
        command = next((c for c in map(self.command, range(len(self.commands))) if c["id"] == paused["command"]), None)
        if command is None:
            raise ValueError('the script no longer has this command. When you corrected the script, answer {"restart": true}')
        new_args = repair.validate(command, patch)
        self.journal.add("patch", case=self.case["id"], command=command["id"], before=command["args"], after=new_args)
        self.state["patches"][command["id"]] = new_args
        self.state["repairs"][command["id"]] = self.state["repairs"].get(command["id"], 0) + 1
        self.state.update(paused=None, status=RUNNING)
        self.save()

    def interrupted(self):
        """The command that was sent when an earlier run died, when sending it again could do it twice. None when there is none."""
        if self.state["cursor"] >= len(self.commands):
            return None
        command, last = self.command(self.state["cursor"]), None
        if command["op"] not in ops.ONCE or ops.is_assertion(command["op"], command["args"]):
            return None
        for row in self.journal.events():
            if row.get("case") != self.case["id"]:
                continue
            if row["event"] == "restart":
                last = None
            elif row.get("command") == command["id"] and row.get("run") == self.state["run_key"]:
                last = "sent" if row["event"] == "intent" else row["status"] if row["event"] == "result" else last
        return command if last in ("sent", "ok", "unknown") else None

    def hold(self, command, why) -> dict:
        """Hand the case over at a command nobody can send again safely."""
        _, reason = self.effect_unknown(command, why)
        self.state.update(status=PAUSED, reason=reason)
        self.save()
        return self.result()

    def effect_unknown(self, command, message):
        """Nobody knows whether `command` took effect: no more writes by the script, the agent looks at the screen and goes on from there."""
        self.state["writes_locked"] = True
        reason = f"{command['id']}: effect unknown ({message}). Check the record in Odoo before retrying any write."
        request = {"case": self.case["id"], "command": command["id"], "mode": "drive", "unknown": True, "browser": self.executor.name, "op": command["op"],
                   "args": command["args"], "error": reason, "testcase": self.case, "since": time.strftime(STAMP),
                   "controls": self.executor.controls(),
                   "screenshot": self.executor.snapshot(f"{self.case['id']}/repair-{command['id']}")}
        self.journal.add("paused", **{k: v for k, v in request.items() if k not in ("testcase", "controls")})
        self.split_steps(request, command["step"])
        self.state["paused"] = request
        return PAUSED, reason

    def finish(self, status, reason=""):
        status, reason = verdict(self.state, status, reason)
        if status not in (PASS, PAUSED):                       # the case failed elsewhere: its pictures are kept, nobody has to judge them
            for step in self.state["steps"].values():
                step["status"] = "NOT_RUN" if step["status"] == LOOK else step["status"]
        self.state.update(status=status, reason=reason)
        self.journal.add("case-end", case=self.case["id"], status=status, reason=reason)
        self.save()
        return self.result()

    def clean_up(self):
        """Put back what other cases depend on. It says nothing about the result: a group that cannot be done (its record was never made) is left."""
        for number, group in enumerate(self.recipe.get("cleanup", []), 1):
            for command in group:
                done = self.executor.perform({"id": f"cleanup{number}", "step": 0, "op": command["op"], "args": resolve(command["args"], self.state)})
                if done["status"] != "ok":
                    self.journal.add("cleanup-left", case=self.case["id"], group=number, op=command["op"], message=done.get("message", ""))
                    break

    def result(self):
        for item in self.recipe["expected"]:
            self.step(item["step"])
        return result_of(self.case, self.state)

    def run(self) -> dict:
        if self.state["status"] != RUNNING:
            return self.result()
        while self.state["cursor"] < len(self.commands):
            if self.stopped():
                return self.finish(STOPPED, "stopped by the user")
            index = self.state["cursor"]
            command = self.command(index)
            before = self.commands[index - 1]["step"] if index else command["step"]
            if before != command["step"] and self.state.get("closed") != before:       # once: the AI may have moved the screen since
                self.close_step(before)
                self.state["closed"] = before
            fix = None
            if command["id"] in self.state["patches"]:
                fix = repair.button_fix(self.executor, self.commands[index], command["args"], self.case["id"])
            elif self.button_fixes:
                reused = repair.reusable_button(self.executor, command, self.button_fixes)
                if reused:
                    self.journal.add("patch-reused", case=self.case["id"], command=command["id"], **reused)
                    self.state["patches"][command["id"]] = reused["after"]
                    command = {**command, "args": reused["after"]}
            outcome, reason = self.execute(command)
            if outcome == PAUSED:
                self.state.update(status=PAUSED, reason=reason)
                self.save()
                return self.result()
            if outcome != PASS:
                self.close_step(command["step"], outcome)
                return self.finish(outcome, reason)
            if fix:
                self.state.setdefault("button_fixes", []).append(fix)
            self.state["cursor"] += 1
            self.save()
        last = self.commands[-1]["step"]
        if self.recipe.get("handoff"):
            if self.stopped():
                return self.finish(STOPPED, "stopped by the user")
            if last in self.checks.values():
                self.close_step(last)
            request = drive_request(self.case, self.executor, "script finished its prepared actions; continue from the current screen")
            request["executed"] = [self.command(i) for i in range(len(self.commands))]
            self.split_steps(request, last + 1 if last in self.checks.values() else last)
            self.state.update(status=PAUSED, reason=request["error"], paused=request, driven=True)
            self.journal.add("paused", case=self.case["id"], command="drive", mode="drive", remaining=request["remaining"])
            self.save()
            return self.result()
        self.close_step(last)
        looks = [s["n"] for s in self.state["steps"].values() if s["status"] == LOOK]
        if looks:                                              # nothing left to do in the browser: it takes the next case
            reason = f"{len(looks)} picture(s) wait for the AI"
            self.state["paused"] = {"case": self.case["id"], "command": "look", "mode": "look", "error": reason, "looks": looks}
            self.journal.add("looks", case=self.case["id"], steps=looks)
            return self.finish(PAUSED, reason)
        return self.finish(PASS)

    def split_steps(self, request, first):
        """The agent takes over at step `first`. What the script already checked is kept and cannot be recorded again."""
        request["remaining"] = [n for n in self.analysis_steps if n >= first]
        request["completed"] = [s for s in self.state["steps"].values() if s["n"] < first]

    def close_step(self, n, outcome=PASS):
        step = self.step(n)
        if step["status"] == "NOT_RUN" or outcome == BLOCKED:
            step["status"] = outcome if outcome != PASS or step["expected"] else "DONE"
        if step["expected"] and step["status"] in (PASS, FAIL):
            step["judged_by"] = "tool"
        clicked = self.state.setdefault("clicked", {}).pop(str(n), [])
        judged = outcome != BLOCKED and any(c["id"] in self.checks or c["op"] == "look" for c in step["commands"])
        if judged and step["shots"] and not (outcome == FAIL and step["commands"][-1]["id"] not in self.checks):
            return                                             # its pictures were taken when it was judged: the screen may have moved on since
        step["shots"] += [c["shot"] for c in clicked if c["shot"] not in step["shots"]]
        step["shots"].append(self.picture_of(n))

    def picture_of(self, n):
        """The screen as it is now, for step `n`."""
        return self.executor.snapshot(f"{self.case['id']}/step-{n}-{len(self.step(n)['shots']) + 1}")

    def keep_picture(self, step, command, result):
        """A check is proven by the picture taken while it compared, with the value outlined. Every control an action
        used is kept, in order, so a reader sees how one screen led to the next. Of fields filled one after the other only the last."""
        if command["id"] not in self.checks:
            kept, fills = self.state.setdefault("clicked", {}).setdefault(str(step["n"]), []), command["op"] in FILLS
            if fills and kept and kept[-1]["fills"]:
                kept.pop()
            if result.get("shot"):
                kept.append({"shot": result["shot"], "fills": fills})
        elif result["status"] in ("ok", "mismatch", "refused"):
            shot = result.get("shot") or self.picture_of(step["n"])
            if shot not in step["shots"]:
                step["shots"].append(shot)

    def goes_on(self, command):
        """Whether a failed check of this command leaves the case running: a `keep_going` script looks for everything that is wrong.
        Only a check that reads the screen: an action that failed leaves a screen the next commands were not written for."""
        return bool(self.recipe.get("keep_going")) and command["id"] in self.checks and command["op"].startswith("expect.")

    def note_failure(self, step, command, result, status):
        """Keep what one failed check of a `keep_going` script saw, with its picture, and let the case go on."""
        message = result.get("message") or f"{command['id']}: the screen does not show the expected result"
        if result["status"] != "mismatch":                  # the control was not found: no comparison, so no picture yet
            step["shots"].append(self.picture_of(step["n"]))
        step.setdefault("failed_shots", []).append(result.get("shot") or step["shots"][-1])
        self.state.setdefault("failures", []).append({"step": step["n"], "command": command["id"], "status": status, "message": message})
        seen = [f["message"] for f in self.state["failures"] if f["step"] == step["n"]]
        worst = FAIL if status == FAIL or step["status"] == FAIL else BLOCKED
        step.update(actual="\n".join(seen), status=worst)

    def add_check(self, step, command, result, ok):
        """What was compared, so a reader can judge whether it proves the expected result."""
        if command["id"] in self.checks:
            step.setdefault("checks", []).append({"op": command["op"], "args": resolve(command["args"], self.state),
                                                  "actual": result.get("actual"), "ok": ok})

    def look(self, command):
        """Take the picture a person would look at and go on. The step may also have checks by command: they stay."""
        step = self.step(command["step"])
        shot = self.executor.snapshot(f"{self.case['id']}/look-{command['id']}", full=bool(command["args"].get("full")))
        if not shot:
            return BLOCKED, f"{command['id']}: no picture could be taken"
        step.setdefault("looks", []).append({"ask": command["args"]["ask"], "shot": shot})
        step["shots"].append(shot)
        step["commands"].append({"id": command["id"], "op": "look", "status": "ok"})
        step["status"] = LOOK                                  # a failed check of this step stays in `failures`
        return PASS, ""

    def execute(self, command):
        """Run one command. Returns (PASS|FAIL|BLOCKED|PAUSED, reason). A locator problem is retried once, then paused for a repair."""
        if command["op"] == "look":
            return self.look(command)
        write = ops.may_write(command["op"], command["args"])
        if write and self.state["writes_locked"]:
            return BLOCKED, "writes are locked after a command whose effect is unknown"
        for attempt in (1, 2):
            run_key = self.state["run_key"]                        # tells the attempts of a case apart: see `interrupted`
            self.journal.add("intent", case=self.case["id"], command=command["id"], op=command["op"], attempt=attempt, run=run_key)
            result = self.executor.perform({**command, "args": resolve(command["args"], self.state)})
            self.journal.add("result", case=self.case["id"], command=command["id"], status=result["status"], message=result.get("message", ""), run=run_key)
            step = self.step(command["step"])
            step["commands"].append({"id": command["id"], "op": command["op"], "status": result["status"]})
            status = result["status"]
            self.keep_picture(step, command, result)
            if status == "ok":
                if command["op"] in ops.READS:
                    self.state["outputs"][command["id"]] = result["value"]
                if command["id"] in self.checks:
                    self.add_check(step, command, result, True)
                    if step["status"] not in (FAIL, BLOCKED):      # a later check that passes hides no earlier one that did not
                        step.update(actual=result.get("actual"), status=LOOK if step["status"] == LOOK else "PASS")
                return PASS, ""
            if status in ("mismatch", "refused"):
                self.add_check(step, command, result, False)
                if status == "mismatch" and self.goes_on(command):
                    self.note_failure(step, command, result, FAIL)
                    return PASS, ""
                step.update(actual=result.get("actual") if status == "mismatch" else result.get("message"), status="FAIL")
                return FAIL, result.get("message") or f"{command['id']}: the screen does not show the expected result"
            if status == "blocked":
                return BLOCKED, f"{command['id']}: {result.get('message', '')}"
            if status == "unknown" and attempt == 1 and command["op"] in REPEATABLE:
                continue
            if status == "unknown":
                return self.effect_unknown(command, result.get("message", ""))
        if self.goes_on(command):
            self.note_failure(step, command, result, BLOCKED)
            return PASS, ""
        if ops.is_assertion(command["op"], command["args"]) or self.state["repairs"].get(command["id"], 0) >= repair.MAX_REPAIRS:
            return BLOCKED, f"{command['id']}: {result.get('message', 'control not found')}"
        request = {"case": self.case["id"], "command": command["id"], "browser": self.executor.name, "op": command["op"], "args": command["args"],
                   "error": result.get("message", ""), "controls": self.executor.controls(),
                   "screenshot": self.executor.snapshot(f"{self.case['id']}/repair-{command['id']}")}
        self.journal.add("paused", **request)
        self.state["paused"] = request
        return PAUSED, request["error"]
