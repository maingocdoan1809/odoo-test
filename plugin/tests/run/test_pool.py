"""A stuck case keeps its browser and the AI is asked at once, while the other cases go on."""
import json
import threading

import pytest

from oqa import home, session
from oqa.browser import client
from oqa.cli import main
from oqa.dashboard import app, inbox
from oqa.run import engine, pool
from tests.run.test_run import GOOD, MISSING, envelope, fake_browser, keyed, ok, side_by_side  # noqa: F401 - fixtures


class Browsers:
    """Stands in for `client` and `DaemonExecutor`: browsers that are open or not, and what each was asked."""

    def __init__(self):
        self.open, self.log, self.lock, self.most = set(), [], threading.Lock(), 0

    def meta(self, name):
        return name

    def alive(self, name):
        return name in self.open

    def start(self, name, *_):
        self.open.add(name)

    def executor(self, name, folder):
        return Executor(self, name)


class Executor:
    def __init__(self, browsers, name):
        self.browsers, self.name, self.case = browsers, name, ""

    def perform(self, command):
        with self.browsers.lock:
            self.browsers.log.append((self.case, command["id"], command["op"], json.dumps(command["args"]), self.name))
        wrong = command["op"] == "click" and command["args"]["label"].startswith("Wrong")
        return {"status": "locator", "message": "no such button"} if wrong else {"status": "ok", "actual": "Done", "value": None}

    def button_context(self, op, before, after):
        return {"model": "sale.order"}

    def snapshot(self, name, full=False):
        return f"{name}.png"

    def controls(self):
        return []

    def reset(self):
        pass


class Agent(pool.NoAgent):
    """An AI that answers one request after another, as `answer(paused)` says."""

    def __init__(self, folder, answer, wait=True):
        self.folder, self.answer, self.wait, self.asked, self.here = folder, answer, wait, [], True

    def listening(self):
        return self.here

    def working_on(self, case_id):
        return False

    def ask(self, paused):
        self.asked.append(paused["case"])
        self.answer(self, paused)

    def fix(self, paused, label="Right"):
        self.patch(paused, {"args": {"label": label}})

    def patch(self, paused, patch):
        home.write_json(session.patch_file(self.folder, paused["case"]), patch)


def script(label="Right", own_names=True, **more):
    value = "A{run}" if own_names else "A"
    return {"commands": [{"id": "c1", "step": 1, "op": "set", "args": {"values": {"name": value}}}, {"id": "c2", "step": 1, "op": "click", "args": {"label": label}},
                         {"id": "c3", "step": 1, "op": "expect.field", "args": {"name": "state", "equals": "Done"}}], "expected": [{"step": 1, "check": "c3"}], **more}


@pytest.fixture
def run_pool(tmp_path, monkeypatch):
    """run(scripts, answer) -> (pool, agent). Every case of `scripts` is run by three workers."""
    browsers = Browsers()
    monkeypatch.setattr(pool, "client", browsers)
    monkeypatch.setattr(pool, "DaemonExecutor", browsers.executor)
    monkeypatch.setattr(pool, "TICK", 0.005)
    monkeypatch.setattr(pool, "LISTEN_EVERY", 0)

    def run(scripts, answer=Agent.fix, parallel=3, wait=True, latest=lambda case, recipe: recipe):
        cases = [({"id": case_id, "title": "", "steps": [{"n": 1, "action": "a", "expected": "e"}]}, recipe) for case_id, recipe in scripts.items()]
        agent = answer if isinstance(answer, Agent) else Agent(tmp_path, answer, wait)
        meta = {"workspace": "w", "env": "main", "profile": "admin"}
        made = pool.Pool("s-1", tmp_path, meta, False, lambda line: None, latest, agent)
        keep = made.keep

        def counted(*args):
            keep(*args)
            browsers.most = max(browsers.most, sum(1 for h in made.held.values() if h.slot))
        made.keep = counted
        made.load(cases)
        made.run(parallel)
        return made, agent
    run.browsers, run.folder = browsers, tmp_path
    return run


def until(done, turns=1000):
    """Look again and again, for at most `turns` hundredths of a second."""
    pause = threading.Event()
    return any(done() or pause.wait(0.01) for _ in range(turns))


def statuses(made):
    return [made.results[case_id]["status"] for case_id in sorted(made.results)]


def of(browsers, case_id):
    return [row for row in browsers.log if row[0] == case_id]


def test_one_stuck_case_of_a_hundred_is_repaired_while_the_others_run(run_pool):
    passed = []

    def answer(agent, paused):
        passed.append(sum(home.read_json(p)["status"] == "PASS" for p in (agent.folder / "results").glob("*.json")))
        agent.fix(paused)
    names = [f"TC-{n:03}" for n in range(1, 101)]
    made, agent = run_pool({name: script("Wrong" if name == "TC-005" else "Right") for name in names}, answer)
    assert statuses(made) == ["PASS"] * 100 and agent.asked == ["TC-005"] and passed[0] < 50              # not after the other 95
    commands = of(run_pool.browsers, "TC-005")
    assert [c[1] for c in commands] == ["c1", "c2", "c2", "c2", "c3"]                                      # c1 is not done again
    assert len({c[4] for c in commands}) == 1                                                             # all on one browser


@pytest.mark.parametrize("own_names", [True, False])
def test_twenty_cases_with_the_same_wrong_button_need_the_ai_once(run_pool, own_names):
    names = [f"TC-{n:03}" for n in range(1, 41)]
    made, agent = run_pool({name: script("Wrong" if n < 20 else "Right", own_names) for n, name in enumerate(names)})
    assert statuses(made) == ["PASS"] * 40 and len(agent.asked) == 1
    assert run_pool.browsers.most <= pool.HELD_BROWSERS


@pytest.mark.parametrize("own_names", [True, False])
def test_stuck_cases_hold_a_limited_number_of_browsers(run_pool, own_names):
    waiting = []

    def answer(agent, paused):                                                                            # the AI is slow: it starts when nothing else can go on
        waiting.append(paused)
    agent = Agent(run_pool.folder, answer)
    names = [f"TC-{n:03}" for n in range(1, 13)]
    result = []
    thread = threading.Thread(target=lambda: result.append(run_pool({name: script(f"Wrong {name}", own_names) for name in names}, agent)))
    thread.start()
    expected = 12 if own_names else pool.HELD_BROWSERS                                                    # cases with fixed names wait for a free screen
    assert until(lambda: len(waiting) == expected)
    until(lambda: len(waiting) > expected, 10)                                                            # and no more than those
    assert len(waiting) == expected and run_pool.browsers.most == pool.HELD_BROWSERS
    agent.answer = Agent.fix
    for paused in list(waiting):
        agent.fix(paused)
    thread.join(20)
    made, _ = result[0]
    assert statuses(made) == ["PASS"] * 12
    again = [name for name in names if [c[1] for c in of(run_pool.browsers, name)].count("c1") > 1]
    assert len(again) == (12 - pool.HELD_BROWSERS if own_names else 0)                                    # only those without a screen started over


def test_without_an_agent_the_run_ends_and_the_screens_stay(run_pool):
    agent = Agent(run_pool.folder, Agent.fix)
    agent.here = False
    made, _ = run_pool({"TC-1": script("Wrong"), "TC-2": script()}, agent)
    assert statuses(made) == ["PAUSED", "PASS"] and agent.asked == []
    agent.fix({"case": "TC-1"})
    made, _ = run_pool({"TC-1": script("Wrong"), "TC-2": script()}, agent)                                # the next run goes on from that command
    assert statuses(made) == ["PASS", "PASS"] and [c[1] for c in of(run_pool.browsers, "TC-1")].count("c1") == 1


def test_a_run_that_may_not_wait_asks_and_ends(run_pool):
    made, agent = run_pool({"TC-1": script("Wrong"), "TC-2": script()}, lambda agent, paused: None, wait=False)
    assert statuses(made) == ["PAUSED", "PASS"] and agent.asked == ["TC-1"]


def test_the_agent_can_do_the_missing_step_and_the_script_goes_on(run_pool, monkeypatch):
    perform, prepared = Executor.perform, []

    def closed_dialog(self, command):
        if command["op"] == "click" and not prepared:
            return {"status": "locator", "message": "a dialog is in the way"}
        return perform(self, command)
    monkeypatch.setattr(Executor, "perform", closed_dialog)

    def answer(agent, paused):
        prepared.append(paused["browser"])
        agent.patch(paused, {"retry": True})
    made, _ = run_pool({"TC-1": script(own_names=False)}, answer)
    assert statuses(made) == ["PASS"] and prepared == ["run-s-1"] and [c[1] for c in of(run_pool.browsers, "TC-1")] == ["c1", "c2", "c3"]


def test_a_corrected_script_is_read_again_and_starts_a_new_attempt(run_pool):
    made, _ = run_pool({"TC-1": script("Wrong")}, lambda agent, paused: agent.patch(paused, {"restart": True}), latest=lambda case, recipe: script())
    names = [c[3] for c in of(run_pool.browsers, "TC-1") if c[1] == "c1"]
    assert statuses(made) == ["PASS"] and len(names) == len(set(names)) == 2                              # new names, so no second record


def test_a_refused_repair_is_asked_again(run_pool):
    def answer(agent, paused):
        agent.fix(paused, "Wrong" if len(agent.asked) == 1 else "Right")                                  # the first one changes nothing
    made, agent = run_pool({"TC-1": script("Wrong")}, answer)
    assert statuses(made) == ["PASS"] and agent.asked == ["TC-1", "TC-1"]


@pytest.mark.parametrize("own_names,mode,attempts", [(True, None, 2), (False, "drive", 1)])
def test_a_lost_screen_starts_over_only_when_nothing_is_made_twice(run_pool, own_names, mode, attempts):
    def answer(agent, paused):
        if paused.get("mode") == "drive":
            agent.here = False
            return
        run_pool.browsers.open.clear()                                                                    # the window was closed
        agent.fix(paused)
    made, _ = run_pool({"TC-1": script("Wrong", own_names)}, answer)
    result = made.results["TC-1"]
    assert result["status"] == ("PAUSED" if mode else "PASS") and (result["paused"] or {}).get("mode") == mode
    assert [c[1] for c in of(run_pool.browsers, "TC-1")].count("c1") == attempts


def test_a_case_the_ai_finished_or_gave_up_is_taken_over_from_its_state(run_pool):
    def answer(agent, paused):
        state = home.read_json(session.state_file(agent.folder, paused["case"]))
        home.write_json(session.state_file(agent.folder, paused["case"]), {**state, "status": "PASS" if paused.get("mode") else "BLOCKED", "paused": None})
    made, agent = run_pool({"TC-1": None, "TC-2": script("Wrong"), "TC-3": script(), "TC-4": None}, answer)
    assert statuses(made) == ["PASS", "BLOCKED", "PASS", "PASS"]
    assert [c for c in agent.asked if c != "TC-2"] == ["TC-1", "TC-4"]                                    # one after the other


def test_a_script_that_changed_shared_data_puts_it_back_before_it_waits(run_pool):
    back = {"cleanup": [[{"op": "discard", "args": {}}]]}
    order = []

    def answer(agent, paused):
        order.extend(c[1] for c in of(run_pool.browsers, "TC-1"))
        agent.fix(paused)
    made, _ = run_pool({"TC-1": script("Wrong", **back)}, answer)
    assert statuses(made) == ["PASS"] and order == ["c1", "c2", "c2", "cleanup1"]


def test_a_case_that_must_run_alone_waits_until_nothing_is_held(run_pool):
    asked = []

    def answer(agent, paused):
        until(lambda: False, 5)
        asked.append(len(of(run_pool.browsers, "TC-2")))
        agent.fix(paused)
    made, _ = run_pool({"TC-1": script("Wrong"), "TC-2": script(alone="it changes the language")}, answer)
    assert statuses(made) == ["PASS", "PASS"]
    assert asked == [0]


def test_stop_ends_a_run_that_waits_for_the_ai(run_pool):
    made, _ = run_pool({"TC-1": script("Wrong")}, lambda agent, paused: (agent.folder / "stop").write_text("stop"))
    assert statuses(made) == ["PAUSED"] and not session.is_running(run_pool.folder)


def test_ctrl_c_ends_every_case_after_its_command(run_pool, monkeypatch):
    def poll(self):
        if len(run_pool.browsers.log) > 5:
            raise KeyboardInterrupt
    monkeypatch.setattr(pool.Pool, "poll", poll)
    with pytest.raises(KeyboardInterrupt):
        run_pool({f"TC-{n}": script() for n in range(200)})
    states = [home.read_json(p)["status"] for p in (run_pool.folder / "run-state").glob("*.json")]
    assert len(states) < 200 and set(states) <= {"PASS", "RUNNING"}                                       # nothing is given a false result


def test_the_listening_agent_repairs_a_case_while_the_run_goes_on(side_by_side):
    """Through the real commands: queue, browser processes, `dashboard next` and `done`."""
    sid, folder, prepare = side_by_side
    prepare({"expect": ok(actual="Đã xác nhận"), "snapshot": ok(data={"controls": []}),
             "click": lambda r: envelope(0) if r["args"].get("label") == "Đúng" else MISSING})
    recipe = keyed("TC-SO-02")
    next(c for c in recipe["commands"] if c["op"] == "click")["args"] = {"label": "Đúng"}
    home.write_json(folder / "recipes" / "TC-SO-02.json", recipe)
    assert main(["recipe", "approve", sid, "--offline"]) == 0
    inbox.beat()
    code = []
    thread = threading.Thread(target=lambda: code.append(main(["run", sid, "--no-live", "--wait-ai", "--parallel", "1"])))
    thread.start()
    tasks = []
    assert until(lambda: tasks.append(inbox.take_next()) or tasks[-1])
    task = tasks[-1]
    assert until(lambda: (home.read_json(folder / "results" / "TC-SO-02.json") or {}).get("status") == "PASS")   # the other case passes while the AI thinks
    assert task["params"]["case"] == "TC-SO-01" and thread.is_alive() and session.is_running(folder)
    assert main(["run", sid, "--no-live", "--resume"]) == 2                                               # a second run would share its browsers
    before = home.read_json(session.state_file(folder, "TC-SO-01"))
    home.write_json(session.patch_file(folder, "TC-SO-01"), {"args": {"label": "Đúng"}})
    until(lambda: False, 50)                                                                              # the run leaves the repair alone until the agent says done
    assert main(["dashboard", "done", task["id"]]) == 0
    thread.join(20)
    state = home.read_json(session.state_file(folder, "TC-SO-01"))
    assert code == [0] and state["status"] == "PASS" and state["run_key"] == before["run_key"]
    assert client.running_in(folder) == [] and not session.is_running(folder)
    app.on_job_exit({"argv": ["run", sid], "exit": 0, "session": sid})
    assert inbox.take_next() is None


def test_an_answer_given_while_the_run_was_ending_is_not_asked_for_again(side_by_side):
    sid, folder, _ = side_by_side
    pause = {"case": "TC-SO-01", "command": "c3", "op": "click", "args": {"label": "x"}, "error": "not found"}
    home.write_json(session.state_file(folder, "TC-SO-01"), {**engine.new_state(), "status": "PAUSED", "paused": pause})
    home.write_json(session.patch_file(folder, "TC-SO-01"), {"args": {"label": "y"}})
    app.on_job_exit({"argv": ["run", sid], "exit": 20, "session": sid})
    assert inbox.take_next() is None


class Reviewer(Agent):
    """Looks over a case that did not pass when `done` is called, not before."""

    def __init__(self, folder):
        super().__init__(folder, Agent.fix)
        self.looked, self.open = [], []

    def review(self, case_id):
        self.looked.append(case_id)
        self.open.append(case_id)

    def reviewing(self):
        return list(self.open)


def wrong_answer():
    return {"commands": [{"id": "c1", "step": 1, "op": "expect.field", "args": {"name": "state", "equals": "Other"}}], "expected": [{"step": 1, "check": "c1"}]}


def test_a_case_that_fails_is_looked_over_at_once_and_the_run_stays_open_for_it(run_pool, monkeypatch):
    monkeypatch.setattr(Executor, "perform", lambda self, command: {"status": "mismatch", "actual": "Done", "message": "not Other"}
                        if command["args"].get("equals") == "Other" else {"status": "ok", "actual": "Done", "value": None})
    agent, ended = Reviewer(run_pool.folder), []
    thread = threading.Thread(target=lambda: ended.append(run_pool({"TC-001": wrong_answer(), "TC-002": script()}, agent)))
    thread.start()
    assert until(lambda: agent.looked == ["TC-001"] and (run_pool.folder / "results" / "TC-002.json").is_file())
    until(lambda: not thread.is_alive(), 20)
    assert thread.is_alive()                                             # both cases ran, the AI is still looking at one
    agent.open.clear()
    thread.join(20)
    assert not thread.is_alive() and statuses(ended[0][0]) == ["FAIL", "PASS"]


def test_without_a_waiting_run_nobody_is_asked_to_look_over(run_pool, monkeypatch):
    monkeypatch.setattr(Executor, "perform", lambda self, command: {"status": "mismatch", "actual": "Done", "message": "no"})
    agent = Reviewer(run_pool.folder)
    agent.wait = False
    run_pool({"TC-001": wrong_answer()}, agent)
    assert agent.looked == []
