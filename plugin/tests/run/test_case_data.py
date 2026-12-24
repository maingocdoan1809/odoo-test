"""Cases that need data: which run together, and what is in the database while they do."""
from types import SimpleNamespace

import pytest

from oqa import home, session
from oqa.errors import OqaError
from oqa.recipe import data as plan
from oqa.recipe import scope
from oqa.run import pool, prepared, report
from oqa.run.case_data import CaseData
from tests.run.test_pool import Agent, Browsers, Executor, of, script, statuses


class Loader:
    """Remembers what is in the database."""
    changed, viewer, prefix = [], SimpleNamespace(uid=2), "AUTO_TEST_"

    def __init__(self, broken=""):
        self.log, self.now, self.broken, self.keep, self.about = [], {}, broken, set(), {"today": "2026-12-23"}

    def open(self):
        if self.broken:
            raise OqaError(self.broken)
        return self

    def sweep(self):
        return {"found": 0, "left": [], "others": 0}

    def load(self, name, data, free=(), reuse=True):
        self.how = free, reuse
        if data["records"][0]["values"].get("name") == "bad":
            raise OqaError("Odoo refused")
        self.log.append("+" + name)
        self.now[name] = data
        return {"made": 1, "again": 0, "reused": 0, "hidden": 0}

    def show(self, name, data, sample):
        return {"records": [{"count": 1, "stored": [{"id": 7, "name": "A", "values": data["records"][0]["values"]}]}]}

    def close(self):
        pass

    def changes(self, name):
        return self.changed

    def unload(self, name):
        self.log.append("-" + name)
        self.now.pop(name, None)
        return []

    def has(self, name):
        return name in self.now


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
        cd = CaseData("s-1", run.loader, told.append, tmp_path)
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


def test_what_was_loaded_is_kept_for_the_report(run_with, tmp_path):
    made, _ = run_with({"TC-1": looks_at(1), "TC-2": looks_at(1), "TC-3": {**looks_at(1), "data": data(1, "bad")}, "TC-4": script()})
    logs = {case: prepared.of(tmp_path, case) for case in made.results}
    assert [logs[c]["status"] for c in ("TC-1", "TC-2", "TC-3")] == ["LOADED", "LOADED", "NOT_LOADED"] and logs["TC-4"] is None
    assert logs["TC-1"]["back"] and logs["TC-1"]["scope"] == logs["TC-2"]["scope"] and logs["TC-3"]["reason"] == "Odoo refused"
    assert logs["TC-1"]["items"][0]["stored"][0]["id"] == 7
    old = prepared.of(tmp_path, "TC-9", looks_at(1))                                                       # run before this was kept
    assert old["status"] == "NOT_RECORDED" and old["items"][0]["asked"] == [{"name": "A", "number": 1}]


def test_a_tag_names_the_session_and_the_case_and_is_not_shared(run_with):
    names = []
    keep = Loader.load
    loader = Loader()
    loader.load = lambda name, row, *how: (names.append(row["records"][0]["values"]["name"]), keep(loader, name, row))[1]
    made, _ = run_with({f"TC-{n}": {**looks_at(1), "data": data(1, "T_{tag}")} for n in (1, 2)}, loader=loader)
    assert statuses(made) == ["PASS"] * 2 and names == ["T_s-1-TC-1", "T_s-1-TC-2"]


def test_the_report_shows_the_data_above_the_steps():
    log = {"status": "LOADED", "reason": "", "at": "10:00", "back": "10:05", "left": ["task 3"], "items": [
        {"kind": "none", "model": "sla", "asked": [[["name", "=", "A"]]], "count": 0, "stored": []},
        {"kind": "change", "model": "p", "asked": [{"value": "10"}], "count": 1, "stored": [{"id": 5, "name": "limit", "values": {"value": "10"}, "before": {"value": "17"}}]},
        {"kind": "records", "model": "task", "asked": [{"name": "R{n}"}], "count": 9, "stored": [{"id": 7, "name": "R0", "values": {"name": "R0"}}]}]}
    head, none, change, made = report.data_rows(log)
    assert head[3:] == ("Loaded 10:00", "LOADED", "Every field was compared with the script after loading\nTaken back 10:05\nNot taken back: task 3")
    assert none[3] == "0 existing records hidden until the case was over" and change[3] == "#5 limit\nvalue: 17 -> 10"
    assert made[1:4] == ("Use or create 9: task", "name: R{n}", "#7 R0\nname: R0") and made[5] == "First 1 of 9 records\nRead back from Odoo"
    assert report.data_summary(log) == "1 p (changed), 9 task" and report.data_rows(None) == [] and report.data_summary(None) == ""


@pytest.mark.parametrize("changed,loads", [([], 1), ([{"model": "task", "id": 7, "field": "stage", "asked": "a", "stored": "b", "by": 2}], 3)])
def test_cases_that_click_go_on_with_data_that_is_still_the_same(run_with, changed, loads):
    loader = Loader()
    loader.changed = changed
    run_with({f"TC-{n}": looks_at(1, "click") for n in range(3)}, loader=loader)
    assert sum(row[0] == "+" for row in loader.log) == loads and loader.now == {}


def moved(by, field="stage"):
    return [{"model": "task", "id": 7, "field": field, "asked": "completed", "stored": "paused", "by": by}]


@pytest.mark.parametrize("changed,more,status,note", [
    ([], {}, "PASS", "same"),
    (moved(2), {}, "BLOCKED", "changed"),                                                              # the case only looks: whoever it was, it was not the case
    (moved(2), {"op": "save", "args": {}}, "PASS", "changed by the case"),
    (moved(1), {"op": "save", "args": {}}, "BLOCKED", "changed"),                                      # the case writes, but another user or a cron did this
    (moved(1), {"changes": ["stage"]}, "PASS", "changed by the case")])
def test_a_result_on_data_that_changed_does_not_count(run_with, tmp_path, changed, more, status, note):
    loader = Loader()
    loader.changed = changed
    recipe = looks_at(1, **{k: v for k, v in more.items() if k != "changes"})
    recipe["data"] = {**recipe["data"], "may_differ": more.get("changes", [])}
    made, _ = run_with({"TC-1": recipe}, loader=loader)
    assert statuses(made) == [status] and prepared.of(tmp_path, "TC-1")["checked"]["note"] == note
    assert ("proves nothing: task 7 stage: 'completed' -> 'paused'" in made.results["TC-1"]["reason"]) is (status == "BLOCKED") and loader.now == {}


@pytest.mark.parametrize("values,commands,free", [
    ({"name": "AUTO_TEST_{n}", "stage": "done"}, "x", ["name"]), ({"name": "AUTO_TEST_7"}, "x", ["name"]), ({"name": "SLA_{run}"}, "x", ["name"]),
    ({"name": "AUTO_TEST_7"}, "find('AUTO_TEST_'+k)", []),                                                # the case puts the name together itself
    ({"name": "SLA_{run}"}, "SLA_{run}", []), ({"name": "Code {n}"}, "Code 1", []), ({"name": "{tag}"}, "x {tag}", []), ({"name": "{tag}"}, "x", ["name"]),
    ({"name": "assigned member to awaInfo"}, "x", []), ({"day": "{today}"}, "x", [])])
def test_which_fields_are_only_labels(values, commands, free):
    recipe = {"commands": [{"op": "playwright", "args": {"code": commands}}], "data": {"records": [{"id": "a", "model": "x", "values": values}]}}
    assert plan.labels(recipe, "AUTO_TEST_") == [free]


def test_only_a_case_that_looks_may_use_existing_records(run_with):
    for more, reuse in (({}, True), ({"op": "save", "args": {}}, False)):
        run_with({f"TC-{reuse}": looks_at(1, **more)})
        assert run_with.loader.how[1] is reuse


def test_a_stopped_run_loads_nothing_for_the_cases_that_are_left(run_with, tmp_path):
    (tmp_path / "stop").write_text("stop")
    made, _ = run_with({f"TC-{n}": looks_at(n) for n in range(5)})
    assert statuses(made) == ["STOPPED"] * 5 and run_with.loader.log == [] and run_with.browsers.log == []
