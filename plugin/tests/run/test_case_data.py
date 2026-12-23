"""Cases that need data: which run together, and what is in the database while they do."""
import pytest

from oqa import home, session
from oqa.errors import OqaError
from oqa.recipe import scope
from oqa.run import pool
from oqa.run.case_data import CaseData
from tests.run.test_pool import Agent, Browsers, Executor, of, script, statuses


class Loader:
    """Remembers what is in the database."""

    def __init__(self, broken=""):
        self.log, self.now, self.broken, self.about = [], {}, broken, {"today": "2026-12-23"}

    def open(self):
        if self.broken:
            raise OqaError(self.broken)
        return self

    def sweep(self):
        return {"found": 0, "left": []}

    def load(self, name, data):
        if data["records"][0]["values"].get("name") == "bad":
            raise OqaError("Odoo refused")
        self.log.append("+" + name)
        self.now[name] = data

    def unload(self, name):
        self.log.append("-" + name)
        self.now.pop(name, None)
        return []

    def has(self, name):
        return name in self.now

    def close(self, keep=False):
        self.log.append("keep" if keep else "close")


def data(value, name="A"):
    return {"records": [{"id": "a", "model": "x", "values": {"name": name, "number": value}}]}


def looks_at(value, op="search", **more):
    """A case on a screen that counts everything."""
    args = {"search": {"field": "name", "value": "x"}, "click": {"label": "Right"}}.get(op, more.pop("args", {}))
    return {"commands": [{"id": "c1", "step": 1, "op": op, "args": args}, {"id": "c2", "step": 1, "op": "expect.count", "args": {"n": 1}}],
            "expected": [{"step": 1, "check": "c2"}], "data": data(value), **more}


@pytest.fixture
def run_with(tmp_path, monkeypatch):
    browsers = Browsers()
    monkeypatch.setattr(pool, "client", browsers)
    monkeypatch.setattr(pool, "DaemonExecutor", browsers.executor)
    monkeypatch.setattr(pool, "TICK", 0.005)
    monkeypatch.setattr(pool, "LISTEN_EVERY", 0)
    seen = []                                                            # (case, the data in the database) at every command
    perform = Executor.perform

    def watched(self, command):
        seen.append((self.case, tuple(d["records"][0]["values"]["number"] for d in run.loader.now.values())))
        return perform(self, command)
    monkeypatch.setattr(Executor, "perform", watched)

    def run(scripts, answer=Agent.fix, parallel=3, loader=None):
        run.loader = loader or Loader()
        cases = [({"id": i, "title": "", "steps": [{"n": 1, "action": "a", "expected": "e"}]}, r) for i, r in scripts.items()]
        told = []
        cd = CaseData("s-1", run.loader, told.append)
        made = pool.Pool("s-1", tmp_path, {"workspace": "w", "env": "main", "profile": "admin"}, False, told.append, lambda c, r: r, answer if isinstance(answer, Agent) else Agent(tmp_path, answer), cd)
        made.load(cases)
        cd.begin()
        made.run(parallel)
        cd.end()
        return made, told
    run.browsers, run.seen = browsers, seen
    return run


def test_every_case_sees_only_its_own_data(run_with):
    scripts = {f"TC-{n}": looks_at(n % 3, "click") for n in range(9)}
    made, _ = run_with(scripts)
    assert statuses(made) == ["PASS"] * 9
    assert all(there == (int(case[-1]) % 3,) for case, there in run_with.seen) and run_with.loader.now == {}


def test_cases_that_only_look_share_one_load_and_run_together(run_with):
    made, _ = run_with({f"TC-{n}": looks_at(n % 2) for n in range(8)})
    assert statuses(made) == ["PASS"] * 8
    assert sum(row[0] == "+" for row in run_with.loader.log) == 2                                         # one for each set of data
    assert all(there == (int(case[-1]) % 2,) for case, there in run_with.seen)


def test_other_cases_run_first_and_never_beside_shared_data(run_with):
    made, _ = run_with({"TC-1": looks_at(1), **{f"TC-{n}": script() for n in range(2, 8)}})
    assert statuses(made) == ["PASS"] * 7
    assert all(there == () for case, there in run_with.seen if case != "TC-1") and run_with.seen[-1][0] == "TC-1"


def test_cases_with_records_of_their_own_run_beside_each_other(run_with):
    own = script(data=data(1, "A{run}"))
    assert not scope.whole(own) and pool.independent(own)
    made, _ = run_with({f"TC-{n}": own for n in range(6)})
    assert statuses(made) == ["PASS"] * 6 and len({row[4] for row in run_with.browsers.log}) > 1
    loaded = [row for row in run_with.loader.log if row[0] == "+"]
    assert len(set(loaded)) == 6 and run_with.loader.now == {}


def test_a_stuck_case_gives_way_and_starts_over_with_its_data(run_with):
    """The next case needs other data on the same screen, so the stuck one does not keep its own."""
    asked = []

    def answer(agent, paused):
        asked.append((dict(run_with.loader.now), paused["aside"]))
        agent.fix(paused)
    stuck = looks_at(1, "click")
    stuck["commands"][0]["args"] = {"label": "Wrong"}
    made, _ = run_with({"TC-1": stuck, "TC-2": looks_at(2, "click")}, answer)
    assert statuses(made) == ["PASS", "PASS"] and asked[0][1] is True
    assert all(there == (int(case[-1]),) for case, there in run_with.seen)


def test_the_ai_drives_last_with_the_data_in_place(run_with):
    driven = {**looks_at(1), "handoff": {"1": "drag a point"}, "commands": looks_at(1)["commands"][:1], "expected": []}

    def answer(agent, paused):
        assert [d["records"][0]["values"]["number"] for d in run_with.loader.now.values()] == [1]
        path = session.state_file(agent.folder, paused["case"])
        home.write_json(path, {**home.read_json(path), "status": "PASS", "paused": None})
    made, _ = run_with({"TC-1": driven, "TC-2": looks_at(2), "TC-3": script()}, answer)
    assert statuses(made) == ["PASS"] * 3 and [case for case, _ in run_with.seen][-1] == "TC-1" and run_with.loader.now == {}


@pytest.mark.parametrize("loader,scripts,reason", [
    (None, {"TC-1": {**looks_at(1), "data": data(1, "bad")}, "TC-2": script()}, "Odoo refused"),
    (Loader("no shell here"), {"TC-1": looks_at(1), "TC-2": script()}, "no shell here")])
def test_a_case_without_its_data_is_blocked_and_never_run(run_with, loader, scripts, reason):
    made, _ = run_with(scripts, loader=loader)
    assert statuses(made) == ["BLOCKED", "PASS"] and reason in made.results["TC-1"]["reason"]
    assert of(run_with.browsers, "TC-1") == []
